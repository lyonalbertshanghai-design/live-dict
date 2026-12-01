// 右键菜单“用实时词典翻译”：把选中文字发给本机运行的实时词典（只发到 127.0.0.1）。
const MENU_ID = "livedict-translate";
const ENDPOINT = "http://127.0.0.1:52187/translate";

chrome.runtime.onInstalled.addListener(() => {
  chrome.contextMenus.create({ id: MENU_ID, title: "用实时词典翻译", contexts: ["selection"] });
});

async function readToken() {
  // token.txt 由词典程序启动时写入本扩展目录；网页读不到它
  const r = await fetch(chrome.runtime.getURL("token.txt"), { cache: "no-store" });
  if (!r.ok) throw new Error("no token");
  return (await r.text()).trim();
}

function flag(text, title) {
  chrome.action.setBadgeText({ text });
  chrome.action.setBadgeBackgroundColor({ color: "#d9534f" });
  chrome.action.setTitle({ title });
}

chrome.contextMenus.onClicked.addListener(async (info) => {
  if (info.menuItemId !== MENU_ID || !info.selectionText) return;
  try {
    const r = await fetch(ENDPOINT, {
      method: "POST",
      headers: { "Content-Type": "text/plain;charset=utf-8", "X-LiveDict-Token": await readToken() },
      body: info.selectionText,
    });
    if (!r.ok) throw new Error(String(r.status));
    flag("", "实时词典");
  } catch (e) {
    flag("!", "实时词典没有运行，或扩展需要重新加载（" + e.message + "）");
  }
});
