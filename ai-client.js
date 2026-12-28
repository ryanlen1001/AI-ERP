/**
 * AI ERP MVP 공통 클라이언트 헬퍼 (증빙 첨부·OCR 초안·사전 점검·모듈 연계·감사 확정)
 * integrations.js 및 shell.js 다음에 로드한다.
 */
(function () {
  "use strict";

  var DRAFT_PREFIX = "ai-groupware-pending-draft:";

  var CATEGORY_TO_VOUCHER = {
    payroll: { kind: "general", account: "기타" },
    rent: { kind: "general", account: "임차료" },
    equipment: { kind: "purchase", account: "상품매입" },
    facility: { kind: "purchase", account: "상품매입" },
    software: { kind: "general", account: "지급수수료" },
    marketing: { kind: "general", account: "광고선전비" },
    outsourcing: { kind: "purchase", account: "외주용역비" },
    professional: { kind: "general", account: "지급수수료" },
    travel: { kind: "general", account: "여비교통비" },
    welfare: { kind: "general", account: "복리후생비" },
    entertainment: { kind: "general", account: "접대비" },
    utility: { kind: "general", account: "통신비" },
    etc: { kind: "general", account: "소모품비" }
  };

  var ACCOUNT_TO_CATEGORY = {
    "상품매입": "equipment",
    "원재료비": "equipment",
    "외주용역비": "outsourcing",
    "복리후생비": "welfare",
    "여비교통비": "travel",
    "소모품비": "etc",
    "지급수수료": "professional",
    "통신비": "utility",
    "임차료": "rent",
    "광고선전비": "marketing",
    "접대비": "entertainment",
    "기타": "etc"
  };

  function isServerMode() {
    return location.protocol !== "file:";
  }

  function escapeHtml(s) {
    var div = document.createElement("div");
    div.textContent = s == null ? "" : String(s);
    return div.innerHTML;
  }

  function readFileAsBase64(file) {
    return new Promise(function (resolve, reject) {
      var reader = new FileReader();
      reader.onload = function () {
        var res = String(reader.result || "");
        var idx = res.indexOf(",");
        resolve(idx !== -1 ? res.slice(idx + 1) : res);
      };
      reader.onerror = function () { reject(new Error("파일을 읽을 수 없습니다.")); };
      reader.readAsDataURL(file);
    });
  }

  function postJson(url, payload) {
    return fetch(url, {
      method: "POST",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload || {})
    }).then(function (res) {
      return res.json().catch(function () { return {}; }).then(function (data) {
        return { ok: res.ok, status: res.status, data: data };
      });
    });
  }

  function getJson(url) {
    return fetch(url, { credentials: "same-origin" }).then(function (res) {
      return res.json().catch(function () { return {}; }).then(function (data) {
        return { ok: res.ok, status: res.status, data: data };
      });
    });
  }

  function uploadAttachment(file, scope) {
    if (!isServerMode()) return Promise.resolve({ ok: false, status: 0, data: { error: "공유 서버(server.py) 실행 시 파일 첨부가 가능합니다." } });
    return readFileAsBase64(file).then(function (b64) {
      return postJson("/api/attachments", {
        scope: scope || "receipt",
        filename: file.name,
        contentType: file.type || "application/octet-stream",
        dataBase64: b64
      });
    });
  }

  function ocrDraft(file, scope) {
    if (!isServerMode()) return Promise.resolve({ ok: false, status: 0, data: { error: "공유 서버(server.py) 실행 시 AI 초안 추출이 가능합니다." } });
    return readFileAsBase64(file).then(function (b64) {
      return postJson("/api/ai/ocr-draft", {
        scope: scope || "receipt",
        filename: file.name,
        contentType: file.type || "application/octet-stream",
        dataBase64: b64
      });
    });
  }

  function confirmAudit(aiRunId, targetType, targetId, finalData) {
    if (!aiRunId || !isServerMode()) return Promise.resolve({ ok: true, data: {} });
    return postJson("/api/ai/audit/" + encodeURIComponent(aiRunId) + "/confirm", {
      targetType: targetType,
      targetId: targetId,
      finalData: finalData
    }).catch(function () { return { ok: false, data: {} }; });
  }

  function precheck(scope, draft) {
    if (!isServerMode()) return Promise.resolve({ ok: true, data: { alerts: [], byTarget: {}, summary: {}, draftAlerts: [] } });
    return postJson("/api/ai/precheck", { scope: scope || "all", draft: draft || null })
      .catch(function () { return { ok: false, data: { alerts: [], byTarget: {}, summary: {}, draftAlerts: [] } }; });
  }

  function extractTodo(payload) {
    if (!isServerMode()) return Promise.resolve({ ok: false, status: 0, data: { error: "공유 서버(server.py) 실행 시 할 일 추출이 가능합니다." } });
    return postJson("/api/ai/extract-todo", payload || {});
  }

  function status() {
    if (!isServerMode()) return Promise.resolve({ ok: false, data: {} });
    return getJson("/api/ai/status");
  }

  function audit(limit, feature) {
    if (!isServerMode()) return Promise.resolve({ ok: false, data: {} });
    var qs = "?limit=" + encodeURIComponent(limit || 50) + (feature ? "&feature=" + encodeURIComponent(feature) : "");
    return getJson("/api/ai/audit" + qs);
  }

  function updateSettings(payload) {
    if (!isServerMode()) return Promise.resolve({ ok: false, data: {} });
    return postJson("/api/ai/settings", payload || {});
  }

  function setPendingDraft(targetPage, payload) {
    try {
      sessionStorage.setItem(DRAFT_PREFIX + targetPage, JSON.stringify(payload));
      return true;
    } catch (e) {
      return false;
    }
  }

  function consumePendingDraft(targetPage) {
    try {
      var raw = sessionStorage.getItem(DRAFT_PREFIX + targetPage);
      if (!raw) return null;
      sessionStorage.removeItem(DRAFT_PREFIX + targetPage);
      return JSON.parse(raw);
    } catch (e) {
      return null;
    }
  }

  function attachmentUrl(attId) {
    return attId ? "/api/attachments/" + encodeURIComponent(attId) : "";
  }

  function markAiFilled(elements) {
    (elements || []).forEach(function (el) {
      if (!el) return;
      el.classList.add("is-ai-filled");
      if (!el._aiClearBound) {
        el._aiClearBound = true;
        var clear = function () { el.classList.remove("is-ai-filled"); };
        el.addEventListener("input", clear);
        el.addEventListener("change", clear);
      }
    });
  }

  function clearAiFilled(root) {
    if (!root) return;
    root.querySelectorAll(".is-ai-filled").forEach(function (el) {
      el.classList.remove("is-ai-filled");
    });
  }

  function detectPreviewKind(name, contentType) {
    var ct = String(contentType || "").toLowerCase();
    var nm = String(name || "").toLowerCase();
    if (ct.indexOf("image/") === 0 || /\.(png|jpe?g|webp|gif)$/.test(nm)) return "image";
    if (ct === "application/pdf" || /\.pdf$/.test(nm)) return "pdf";
    if (ct.indexOf("text/") === 0 || /\.txt$/.test(nm)) return "text";
    return "other";
  }

  function clearAttachmentPreview(container) {
    if (!container) return;
    if (container._previewBlobUrl) {
      try { URL.revokeObjectURL(container._previewBlobUrl); } catch (e) {}
      container._previewBlobUrl = "";
    }
    container.innerHTML = "";
    container.hidden = true;
  }

  function renderAttachmentPreview(container, opts) {
    if (!container) return;
    clearAttachmentPreview(container);
    var cfg = opts || {};
    var file = cfg.file || null;
    var url = cfg.url || (cfg.attachmentId ? attachmentUrl(cfg.attachmentId) : "");
    var name = cfg.name || (file && file.name) || "증빙 파일";
    var contentType = cfg.contentType || (file && file.type) || "";
    if (!file && !url) return;

    var kind = detectPreviewKind(name, contentType);
    var src = url;
    if (file) {
      src = URL.createObjectURL(file);
      container._previewBlobUrl = src;
    }

    var kindLabel = kind === "image" ? "이미지" : kind === "pdf" ? "PDF" : kind === "text" ? "텍스트" : "첨부";
    var startCollapsed = !!cfg.collapsed;
    var bodyId = (container.id || "att-prev") + "-body-" + Math.random().toString(36).slice(2, 6);
    var bodyHtml = "";
    if (kind === "image") {
      bodyHtml = '<div class="ai-att-img-wrap"><img class="ai-att-img" src="' + escapeHtml(src) + '" alt="증빙 이미지 미리보기: ' + escapeHtml(name) + '"></div>';
    } else if (kind === "pdf") {
      bodyHtml = '<object class="ai-att-pdf" data="' + escapeHtml(src) + '#toolbar=1&view=FitH" type="application/pdf" aria-label="증빙 PDF 미리보기: ' + escapeHtml(name) + '">' +
        '<div class="ai-att-pdf-fallback">' +
        '<strong>PDF 인라인 미리보기를 지원하지 않는 브라우저입니다.</strong>' +
        '<span>' + escapeHtml(name) + '</span>' +
        (src ? '<a class="btn-secondary btn-sm" href="' + escapeHtml(src) + '" target="_blank" rel="noopener">새 탭에서 PDF 열기 ↗</a>' : "") +
        "</div></object>" +
        '<p class="ai-att-fallback">PDF가 보이지 않으면 위 "새 탭에서 열기"를 눌러 확인하세요.</p>';
    } else if (kind === "text") {
      bodyHtml = '<pre class="ai-att-text">불러오는 중…</pre>';
    } else {
      bodyHtml = '<p class="ai-att-fallback">이 파일 형식은 인라인 미리보기를 지원하지 않습니다.</p>';
    }

    container.innerHTML =
      '<div class="ai-att-preview-head">' +
      '<span class="ai-att-preview-meta"><span class="ai-badge is-link" style="margin-left:0">' + kindLabel + '</span>' +
      '<span class="ai-att-preview-name" title="' + escapeHtml(name) + '">' + escapeHtml(name) + '</span></span>' +
      '<span class="ai-att-preview-actions">' +
      '<button type="button" class="btn-ghost btn-sm" data-att-toggle aria-expanded="' + String(!startCollapsed) + '" aria-controls="' + bodyId + '">' + (startCollapsed ? "미리보기 펼치기" : "미리보기 접기") + "</button>" +
      (src ? '<a class="ai-evidence-link" href="' + escapeHtml(src) + '" target="_blank" rel="noopener">새 탭에서 열기 ↗</a>' : "") +
      '</span></div>' +
      '<div class="ai-att-preview-body" id="' + bodyId + '"' + (startCollapsed ? " hidden" : "") + ">" + bodyHtml + "</div>";
    container.hidden = false;

    var toggleBtn = container.querySelector("[data-att-toggle]");
    var bodyEl = container.querySelector(".ai-att-preview-body");
    if (toggleBtn && bodyEl) {
      toggleBtn.addEventListener("click", function () {
        var nextHidden = !bodyEl.hidden;
        bodyEl.hidden = nextHidden;
        toggleBtn.setAttribute("aria-expanded", String(!nextHidden));
        toggleBtn.textContent = nextHidden ? "미리보기 펼치기" : "미리보기 접기";
      });
    }

    if (kind === "text") {
      var pre = container.querySelector(".ai-att-text");
      if (file && pre) {
        var reader = new FileReader();
        reader.onload = function () { pre.textContent = String(reader.result || "").slice(0, 4000); };
        reader.onerror = function () { pre.textContent = "텍스트를 읽을 수 없습니다."; };
        reader.readAsText(file);
      } else if (url && pre && isServerMode()) {
        fetch(url, { credentials: "same-origin" })
          .then(function (r) { return r.ok ? r.text() : "미리보기를 불러올 수 없습니다."; })
          .then(function (txt) { pre.textContent = String(txt || "").slice(0, 4000); })
          .catch(function () { pre.textContent = "미리보기를 불러올 수 없습니다."; });
      }
    }
  }

  function renderPrecheckCard(alerts, rootPrefix) {
    var list = alerts || [];
    var prefix = rootPrefix || "../";
    if (!list.length) {
      return '<div class="ai-precheck-card is-clean"><strong>✓ 사전 점검 통과</strong><span>중복·이상 금액·증빙 누락·휴폐업 경고가 없습니다.</span></div>';
    }
    var hasDanger = list.some(function (a) { return a.severity === "danger"; });
    return '<div class="ai-precheck-card ' + (hasDanger ? "is-danger" : "is-warn") + '">' +
      '<div class="ai-precheck-head"><strong>⚠ 승인 전 사전 점검 경고 (' + list.length + '건)</strong><span>AI 자동 점검 · 사람 검토 필요</span></div>' +
      '<ul class="ai-precheck-list">' + list.map(function (a) {
        var links = (a.evidenceLinks || []).map(function (l) {
          return '<a class="ai-evidence-link" href="' + prefix + escapeHtml(l.href || "") + '">' + escapeHtml(l.label || "근거 보기") + " →</a>";
        }).join(" ");
        return '<li class="is-' + escapeHtml(a.severity || "warning") + '">' +
          '<span class="ai-sev-pill is-' + escapeHtml(a.severity || "warning") + '">' + escapeHtml(a.title) + "</span>" +
          '<span>' + escapeHtml(a.reason) + "</span>" +
          (links ? ' <span class="ai-evidence-links">' + links + "</span>" : "") +
          "</li>";
      }).join("") + "</ul>" +
      '<div class="ai-precheck-foot">AI는 경고와 근거만 제시합니다. 최종 승인·반려는 담당자가 직접 결정하세요.</div></div>';
  }

  window.GWAI = {
    CATEGORY_TO_VOUCHER: CATEGORY_TO_VOUCHER,
    ACCOUNT_TO_CATEGORY: ACCOUNT_TO_CATEGORY,
    uploadAttachment: uploadAttachment,
    ocrDraft: ocrDraft,
    confirmAudit: confirmAudit,
    precheck: precheck,
    extractTodo: extractTodo,
    status: status,
    audit: audit,
    updateSettings: updateSettings,
    setPendingDraft: setPendingDraft,
    consumePendingDraft: consumePendingDraft,
    attachmentUrl: attachmentUrl,
    markAiFilled: markAiFilled,
    clearAiFilled: clearAiFilled,
    renderAttachmentPreview: renderAttachmentPreview,
    clearAttachmentPreview: clearAttachmentPreview,
    renderPrecheckCard: renderPrecheckCard
  };
})();
