"use strict";
const $ = id => document.getElementById(id);
let state, ticket = "", expiry, pollTimer, secretTimer, busy = false;

let retryTimer, failures = 0, refreshing = false, recovering = false;
class Disconnected extends Error {}

function message(id, text = "") {
  $(id).textContent = text;
  $(id).hidden = !text;
}
function element(tag, text, cls = "") {
  const node = document.createElement(tag);
  node.className = cls;
  node.textContent = text;
  return node;
}
function button(text, cls, handler) {
  const node = element("button", text, cls);
  node.type = "button";
  node.onclick = handler;
  return node;
}
async function request(path, data = {}) {
  let result;
  const abort = new AbortController();
  const timer = setTimeout(() => abort.abort(), path === "status" ? 8000 : 125000);
  try {
    const response = await fetch("./" + path, {
      signal: abort.signal,
      method: "POST", cache: "no-store", redirect: "error",
      headers: {"Content-Type":"application/json","X-Bridge-Panel":"1"},
      body: JSON.stringify(data)
    });
    if (!response.ok) throw Error();
    result = await response.json();
  } catch {
    const error = new Disconnected("Bridge connection interrupted.");
    if (!["status","cancel","login"].includes(path) && !recovering) {
      setTimeout(() => refresh(), 0);
    }
    throw error;
  } finally { clearTimeout(timer); }
  if (result.error) throw Error(result.error);
  return result;
}
function describe(error) {
  return error instanceof TypeError || error instanceof SyntaxError
    ? "Connection lost. Refresh the panel and check the account status." : error.message;
}
function selectTab(settings) {
  $("accounts").hidden = settings;
  $("settings").hidden = !settings;
  $("accountsTab").setAttribute("aria-pressed", String(!settings));
  $("settingsTab").setAttribute("aria-pressed", String(settings));
  message("notice");
  if (settings) checkStatus(false);
}
function cancelStep() {
  clearTimeout(expiry);
  if (ticket) request("cancel", {ticket}).catch(() => {});
  ticket = "";
}
function signIn(open, name = "") {
  cancelStep();
  $("signin").reset();
  $("password").type = "password";
  $("show").textContent = "Show";
  $("username").value = name;
  $("credentials").disabled = $("credentials").hidden = false;
  $("mailRow").hidden = $("codeRow").hidden = $("verify").hidden = true;
  $("verify").removeAttribute("href");
  $("mailbox").required = $("code").required = false;
  $("heading").textContent = "Sign in to Proton";
  message("intro","Use your Proton account to connect this Bridge.");
  message("authError");
  $("submit").textContent = "Sign in";
  $("signin").hidden = !open;
  $("add").hidden = open;
  $("cancel").hidden = !state?.accounts.length;
}
function challenge(data) {
  ticket = data.ticket;
  clearTimeout(expiry);
  expiry = setTimeout(() => {
    signIn(true, $("username").value);
    message("authError","Sign-in expired. Please start again.");
  }, 180000);
  $("credentials").hidden = $("credentials").disabled = true;
  $("cancel").hidden = false;
  $("verify").hidden = !data.verification;
  $("codeRow").hidden = !data.totp;
  $("mailRow").hidden = !data.mailbox;
  $("code").required = !!data.totp;
  $("mailbox").required = !!data.mailbox;
  $("heading").textContent = "Verify your account";
  $("submit").textContent = "Continue";
  if (data.verification) {
    const url = new URL(data.verification);
    if (url.protocol !== "https:") throw Error("Invalid verification address.");
    $("verify").href = url.href;
    message("intro","Complete verification in your browser, then return here and tap Continue.");
  } else {
    message("intro","Complete sign-in within three minutes.");
    $(data.totp ? "code" : "mailbox").focus();
  }
}
$("signin").onsubmit = async event => {
  event.preventDefault();
  if (busy || recovering || refreshing) return;
  busy = true;
  clearTimeout(expiry);
  message("authError");
  message("notice");
  const username = $("username").value.trim();
  const task = request("login", ticket
    ? {ticket, code:$("code").value, mailbox:$("mailbox").value}
    : {username, password:$("password").value});
  ticket = "";
  $("password").value = $("code").value = $("mailbox").value = "";
  $("submit").textContent = "Signing in…";
  for (const id of ["cancel","submit","refresh","settingsTab"]) $(id).disabled = true;
  try {
    const result = await task;
    if (result.ticket) challenge(result);
    else {
      signIn(false);
      await refresh();
    }
  } catch (error) {
    if (error instanceof Disconnected) {
      signIn(false);
      await refresh();
    } else {
      signIn(true, username);
      message("authError",describe(error));
    }
  } finally {
    busy = false;
    for (const id of ["cancel","submit","refresh"]) $(id).disabled = false;
    $("settingsTab").disabled = recovering;
  }
};
$("show").onclick = () => {
  const hide = $("password").type === "text";
  $("password").type = hide ? "password" : "text";
  $("show").textContent = hide ? "Show" : "Hide";
};
$("cancel").onclick = () => signIn(!state.accounts.length);
function start(name = "") {
  if (busy || recovering || refreshing) return;
  signIn(true, name);
  $("signin").scrollIntoView({block:"start"});
  $(name ? "password" : "username").focus();
}
$("add").onclick = () => start();
$("accountsTab").onclick = () => selectTab(false);
$("settingsTab").onclick = () => selectTab(true);
$("refresh").onclick = () => refresh(true);

async function refresh(keep = false) {
  if (refreshing) return;
  refreshing = true;
  clearTimeout(retryTimer);
  $("refresh").disabled = true;
  message("notice");
  try {
    const data = await request("status");
    const preserve = !recovering && keep && state && !$("signin").hidden;
    recovering = false;
    failures = 0;
    $("accountsTab").disabled = false;
    state = data;
    const count = data.accounts.filter(a => a.state === "Connected").length;
    $("dot").className = "ok";
    $("service").textContent = "Bridge online";
    $("summary").textContent = count ? count + " connected" : "Connect mail";
    $("version").textContent = "Version " + data.version;
    $("visible").checked = data.visible;
    $("settingsTab").disabled = false;
    $("list").replaceChildren();
    for (const a of data.accounts) {
      const connected = a.state === "Connected";
      const card = element("article","","card");
      card.append(element("span",a.state,connected ? "badge" : "badge off"),
        element("h2",a.addresses?.[0] || a.username),
        element("p",a.mode + " address mode"));
      if (connected) {
        card.append(button("Integration setup","primary wide",() => details(a)),
          button("Sign out","text danger wide",() => details(a,true)));
      } else if (a.state === "Signed out") {
        card.append(button("Sign in","secondary wide",() => start(a.username)));
      } else card.append(element("p","Wait for Bridge to unlock, then refresh."));
      $("list").append(card);
    }
    if (!preserve) signIn(!data.accounts.length);
  } catch (error) {
    recovering = true;
    clearTimeout(pollTimer);
    $("details").close();
    signIn(false);
    state = null;
    $("accounts").hidden = false;
    $("settings").hidden = true;
    $("accountsTab").setAttribute("aria-pressed","true");
    $("settingsTab").setAttribute("aria-pressed","false");
    $("settingsTab").disabled = $("accountsTab").disabled = true;
    $("list").replaceChildren();
    $("add").hidden = true;
    $("dot").className = "";
    $("service").textContent = "Reconnecting";
    $("summary").textContent = "Waiting for Bridge";
    $("version").textContent = "";
    const delay = Math.min(15, 2 ** Math.min(++failures,4));
    const help = failures >= 5 ? " Check the add-on log if this continues." : "";
    message("notice", "Checking account status again in " + delay + " seconds." + help);
    if (!document.hidden) retryTimer = setTimeout(() => refresh(), delay * 1000);
  } finally {
    refreshing = false;
    $("refresh").disabled = false;
  }
}

function field(title, text, secret, account) {
  const box = element("div","","field");
  const row = element("div","","row");
  const value = element("span",secret ? "••••••••" : text,"value");
  const copy = button("Copy","text",async () => {
    try {
      await navigator.clipboard.writeText(value.textContent);
      message("feedback",title+" copied.");
    } catch {
      const range = document.createRange();
      range.selectNodeContents(value);
      const selection = window.getSelection();
      selection.removeAllRanges();
      selection.addRange(range);
      message("feedback","Press and hold the selected text to copy.");
    }
  });
  row.append(element("span",title,"key"));
  if (secret) {
    copy.hidden = true;
    const reveal = button("Reveal","text",async () => {
      reveal.disabled = true;
      try {
        if (copy.hidden) {
          const result = await request(secret,{account});
          if (!box.isConnected || !$("details").open) return;
          value.textContent = result.value;
          copy.hidden = false;
          reveal.textContent = "Hide";
          clearTimeout(secretTimer);
          secretTimer = setTimeout(() => $("details").close(),60000);
        } else {
          value.textContent = "••••••••";
          copy.hidden = true;
          reveal.textContent = "Reveal";
        }
      } catch (error) { message("feedback",describe(error)); }
      finally { reveal.disabled = false; }
    });
    row.append(reveal);
  }
  row.append(copy);
  box.append(row,value);
  $("fields").querySelector("details").append(box);
}
function quickSetup(a) {
  const box = $("fields");
  const addresses = a.addresses || [];
  const address = element("select");
  if (addresses.length > 1) {
    const label = element("label","Bridge username");
    for (const name of addresses) address.add(new Option(name,name));
    label.append(address);
    box.append(label);
  }
  const scope = element("label","","scope");
  const management = element("input");
  management.type = "checkbox";
  scope.append(management,"Include Bridge management");
  const tip = element("p","Optional. Allows the integration to manage all Bridge accounts. MCP tools stay off until enabled.");
  const fallback = element("textarea","","setupCode");
  fallback.readOnly = true;
  fallback.hidden = true;
  fallback.setAttribute("aria-label","Private setup code");
  const hint = element("p");
  hint.setAttribute("role","status");
  function reset() {
    fallback.hidden = true;
    fallback.value = "";
    hint.textContent = "";
    copy.textContent = "Copy setup code";
  }
  const copy = button("Copy setup code","primary wide",async () => {
    reset();
    management.disabled = address.disabled = copy.disabled = true;
    const pending = request("setup-code",{
      account:a.id, username:address.value || addresses[0], management:management.checked
    }).then(data => {
      if (!copy.isConnected || !$("details").open || !data.value) throw Error("Setup cancelled.");
      return data.value;
    });
    try {
      // Safari requires starting the clipboard operation within the tap gesture.
      if (navigator.clipboard?.write && window.ClipboardItem) {
        const blob = pending.then(value => new Blob([value],{type:"text/plain"}));
        blob.catch(() => {});
        await navigator.clipboard.write([new ClipboardItem({"text/plain":blob})]);
      } else {
        const value = await pending;
        await navigator.clipboard.writeText(value);
      }
      copy.textContent = "Code copied ✓";
      hint.textContent = "Paste in Proton Mail (Bridge) within 5 minutes. Use once and keep private.";
    } catch {
      try {
        fallback.value = await pending;
        fallback.hidden = false;
        fallback.focus();
        fallback.select();
        hint.textContent = "Copy the selected code manually. It expires in 5 minutes.";
        clearTimeout(secretTimer);
        secretTimer = setTimeout(() => $("details").close(),60000);
      } catch (error) { hint.textContent = describe(error); }
    } finally { management.disabled = address.disabled = copy.disabled = false; }
  });
  management.onchange = address.onchange = reset;
  copy.disabled = !addresses.length;
  box.append(scope,tip,copy,fallback,hint);
  const manual = element("details");
  manual.append(element("summary","Manual setup"));
  box.append(manual);
  return manual;
}

function details(a, logout = false) {
  $("fields").replaceChildren();
  $("title").textContent = logout ? "Sign out?" : "Integration setup";
  message("feedback");
  $("done").textContent = logout ? "Cancel" : "Done";
  if (logout) {
    message("explain","Mail clients using "+a.username+" will lose access until you sign in again.");
    $("fields").append(button("Sign out of Bridge","wide danger",async event => {
      event.currentTarget.disabled = true;
      try {
        await request("logout",{account:a.id});
        $("details").close();
        await refresh();
      } catch (error) { message("feedback",describe(error)); }
    }));
  } else {
    message("explain","Copy one code, then paste it into Proton Mail (Bridge) in Home Assistant.");
    const manual = quickSetup(a);
    $("done").className = "text wide";
    field("Host",state.host);
    field("IMAP port","2143");
    field("SMTP port","2525");
    for (const address of a.addresses || []) field("Username",address);
    field("Bridge password","","password",a.id);
    if (state.fingerprint) field("SHA-256",state.fingerprint);
    else manual.append(element("p","Use the matching SHA-256 fingerprints in the add-on log."));
    field("Pairing code (optional)","","pairing",a.id);
    manual.append(element("p","Pairing allows management of all accounts on this Bridge."));
  }
  $("details").showModal();
  $("details").scrollTop = 0;
}
$("close").onclick = $("done").onclick = () => $("details").close();
$("details").onclose = () => {
  clearTimeout(secretTimer);
  $("fields").replaceChildren();
};
document.addEventListener("visibilitychange",() => {
  if (document.hidden) {
    $("details").close();
    $("password").type = "password";
    $("show").textContent = "Show";
    clearTimeout(pollTimer);
    clearTimeout(retryTimer);
  } else if (recovering) refresh();
  else if (!$("settings").hidden) checkStatus(false);
});
$("visible").onchange = async () => {
  const input = $("visible");
  input.disabled = true;
  try {
    state.visible = (await request(input.checked ? "all-mail/show" : "all-mail/hide")).visible;
    message("notice","All Mail visibility updated.");
  } catch (error) { message("notice",describe(error)); }
  finally { input.checked = state.visible; input.disabled = false; }
};
async function checkStatus(begin) {
  clearTimeout(pollTimer);
  $("check").disabled = true;
  try {
    const result = await request(begin ? "check" : "check/status");
    if (result.status === "running") {
      message("result","Checking mailboxes…");
      if (!document.hidden && !$("settings").hidden)
        pollTimer = setTimeout(() => checkStatus(false),5000);
      return;
    }
    message("result",result.status === "complete" ? "Check complete. Missing entries: "+result.missing_entries
      : result.status === "failed" ? "Check failed. Try again later." : "");
  } catch (error) { message("result",describe(error)); }
  $("check").disabled = false;
}
$("check").onclick = () => checkStatus(true);
$("update").onclick = async () => {
  $("update").disabled = true;
  message("release","Checking for updates…");
  try {
    const result = await request("updates");
    message("release",result.available ? "Version "+result.latest+" is available." : "Bridge is up to date.");
  } catch (error) { message("release",describe(error)); }
  finally { $("update").disabled = false; }
};
$("settingsTab").disabled = true;
refresh();
