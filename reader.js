/* Append inside the question editor, after the existing reader script.
   Substitute the HTTPS service origin before use. No server API key belongs here. */
(function () {
  "use strict";
  var endpoint = "https://REPLACE-ME.invalid/exposure";
  var token = "${e://Field/Display_Token}";
  var ids = [
    "${e://Field/__js_Read_01_ID}", "${e://Field/__js_Read_02_ID}",
    "${e://Field/__js_Read_03_ID}", "${e://Field/__js_Read_04_ID}",
    "${e://Field/__js_Read_05_ID}", "${e://Field/__js_Read_06_ID}"
  ];
  var stopped = false, started = false, timer;
  function clean(el) {
    return el ? el.textContent.trim().replace(/\s+/g, " ") : "";
  }
  function reportIssue(pos, code) {
    // Predeclare __js_PT02_Log_01 through __js_PT02_Log_06 in the survey flow.
    if (typeof Qualtrics.SurveyEngine.setJSEmbeddedData === "function" && pos) {
      Qualtrics.SurveyEngine.setJSEmbeddedData("PT02_Log_0" + pos, code);
    }
  }
  async function send(payload, pos) {
    for (var attempt = 0; attempt < 2; attempt++) {
      var ctrl = new AbortController();
      var alarm = setTimeout(function () { ctrl.abort(); }, 4000);
      try {
        var res = await fetch(endpoint, {
          method: "POST", credentials: "omit", mode: "cors", cache: "no-store",
          referrerPolicy: "no-referrer", redirect: "error", keepalive: true,
          headers: {"Content-Type": "application/json"}, body: JSON.stringify(payload),
          signal: ctrl.signal
        });
        if (res.ok) {
          var receipt = await res.json();
          if (receipt.Status === "ok" && receipt.Position === pos) {
            reportIssue(pos, "OK");
            return;
          }
        }
        if (res.status >= 400 && res.status < 500 && res.status !== 408 && res.status !== 429) {
          reportIssue(pos, "REJECTED_" + res.status);
          return;
        }
      } catch (ignore) {
        // Retry one transport failure without changing the displayed article.
      } finally { clearTimeout(alarm); }
      if (!attempt) await new Promise(function (resolve) { setTimeout(resolve, 500); });
    }
    reportIssue(pos, "UNCONFIRMED");
  }
  Qualtrics.SurveyEngine.addOnReady(function () {
    var root = this.getQuestionContainer().querySelector(".sx-reader");
    if (!root) return;
    var check = async function () {
      if (started || stopped || document.visibilityState !== "visible") return;
      var card = root.querySelector(".sx-read-card");
      if (!card || !card.isConnected) return;
      var rect = card.getBoundingClientRect();
      if (rect.height <= 0 || rect.width <= 0 || rect.top >= innerHeight || rect.bottom <= 0 ||
          rect.left >= innerWidth || rect.right <= 0 || getComputedStyle(card).visibility !== "visible") return;
      var match = /^([1-6])\s+of\s+6$/i.exec(clean(root.querySelector(".sx-read-progress")));
      if (!match) return;
      var pos = Number(match[1]);
      var title = clean(root.querySelector(".sx-read-title"));
      var body = clean(root.querySelector(".sx-read-body"));
      if (!title || !body) return;
      started = true;
      clearInterval(timer);
      if (!/^[a-f0-9]{64}\.[a-f0-9]{64}$/.test(token) || !/^[PSET]\d+[PSET]?$/.test(ids[pos-1]) ||
          endpoint.indexOf("REPLACE-ME") !== -1) {
        reportIssue(pos,"CONFIG_ERROR");
        return;
      }
      try {
        var bytes = new TextEncoder().encode(title + "\n" + body);
        var hash = await crypto.subtle.digest("SHA-256", bytes);
        var hex = Array.from(new Uint8Array(hash), function (b) { return b.toString(16).padStart(2, "0"); }).join("");
        await send({display_token:token, position:pos, article_id:ids[pos-1], content_sha256:hex},pos);
      } catch (ignore) { reportIssue(pos, "UNCONFIRMED"); }
    };
    timer = setInterval(check, 400);
    check();
  });
  Qualtrics.SurveyEngine.addOnUnload(function () { stopped = true; clearInterval(timer); });
}());
