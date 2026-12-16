"use strict";
const $ = id => document.getElementById(id);
let state, ticket = "", expiry, pollTimer, secretTimer, busy = false;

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
  const response = await fetch("./" + path, {
    method: "POST", cache: "no-store", redirect: "error",
    headers: {"Content-Type":"application/json","X-Bridge-Panel":"1"},
    body: JSON.stringify(data)
  });
  if (!response.ok) throw Error("Bridge is unavailable. Refresh to try again.");
  const result = await response.json();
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
  if (busy) return;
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
    signIn(true, username);
    message("authError",describe(error));
  } finally {
    busy = false;
    for (const id of ["cancel","submit","refresh","settingsTab"]) $(id).disabled = false;
  }
};
$("show").onclick = () => {
  const hide = $("password").type === "text";
  $("password").type = hide ? "password" : "text";
  $("show").textContent = hide ? "Show" : "Hide";
};
$("cancel").onclick = () => signIn(!state.accounts.length);
function start(name = "") {
  if (busy) return;
  signIn(true, name);
  $("signin").scrollIntoView({block:"start"});
  $(name ? "password" : "username").focus();
}
$("add").onclick = () => start();
$("accountsTab").onclick = () => selectTab(false);
$("settingsTab").onclick = () => selectTab(true);
$("refresh").onclick = () => refresh(true);

async function refresh(keep = false) {
  $("refresh").disabled = true;
  message("notice");
  try {
    const data = await request("status");
    const preserve = keep && state && !$("signin").hidden;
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
    $("dot").className = "";
    $("service").textContent = "Unavailable";
    $("summary").textContent = "Check Bridge";
    $("settingsTab").disabled = true;
    message("notice", describe(error));
  } finally { $("refresh").disabled = false; }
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
  $("fields").append(box);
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
    message("explain","Use these values in Proton Mail (Bridge). Keep passwords and pairing codes private.");
    field("Host",state.host);
    field("IMAP port","2143");
    field("SMTP port","2525");
    for (const address of a.addresses || []) field("Username",address);
    field("Bridge password","","password",a.id);
    if (state.fingerprint) field("SHA-256",state.fingerprint);
    else $("fields").append(element("p","Use the matching SHA-256 fingerprints in the add-on log."));
    field("Pairing code (optional)","","pairing",a.id);
    $("fields").append(element("p","Pairing allows management of all accounts on this Bridge."));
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
  } else if (!$("settings").hidden) checkStatus(false);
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
