// DeepSeek to Localhost Bridge - Content Script
(function () {
  'use strict';

  console.log('%c[DeepSeek Bridge] Loaded on chat.deepseek.com', 'background: #2563eb; color: #fff; padding: 3px 8px; border-radius: 4px;');

  const sentMessageHashes = new Set();
  let lastObservedLength = 0;
  let textStabilityTimer = null;
  let latestExtractedMessage = null;
  let isCurrentlyStreaming = false;

  let appSettings = {
    serverUrl: 'http://localhost:8000/chat/',
    autoSend: true,
    includeThinking: true
  };

  // Track active project workspace
  let lastConfiguredProjectPath = '';
  let lastConfiguredProjectName = '';
  let lastRegisteredUUID = null;

  // Track active isolated Git worktree workspace
  let currentWorktreeState = {
    enabled: false,
    path: '',
    branch: '',
    baseRef: 'HEAD'
  };

  chrome.storage.local.get(['lastProjectPath', 'lastProjectName'], (res) => {
    if (res) {
      if (res.lastProjectPath) lastConfiguredProjectPath = res.lastProjectPath;
      if (res.lastProjectName) lastConfiguredProjectName = res.lastProjectName;
    }
  });

  // 1. Get current DeepSeek session ID
  function getCurrentSessionId() {
    const urlMatch = window.location.pathname.match(/\/a\/chat\/s\/([a-zA-Z0-9_\-]+)/);
    if (urlMatch && urlMatch[1]) {
      return urlMatch[1];
    }
    if (!window.__DEEPSEEK_SESSION_ID__) {
      window.__DEEPSEEK_SESSION_ID__ = 'session_' + Math.random().toString(36).substring(2, 11);
    }
    return window.__DEEPSEEK_SESSION_ID__;
  }

  // Helper to apply session state returned from backend to local UI
  function applySessionFromBackend(session) {
    if (!session) return;
    if (session.project_path) lastConfiguredProjectPath = session.project_path;
    if (session.project_name) lastConfiguredProjectName = session.project_name;
    if (session.permission_mode && MODE_METADATA[session.permission_mode]) {
      activePermissionMode = session.permission_mode;
      chrome.storage.local.set({ permissionMode: activePermissionMode });
      updateModePillUI();
    }
    currentWorktreeState = {
      enabled: Boolean(session.is_worktree_enabled),
      path: session.worktree_path || '',
      branch: session.worktree_branch || '',
      baseRef: session.base_ref || 'HEAD'
    };
    updateWorktreeUI();
    injectHeaderStatusBar();
  }

  // Keep backend updated when DeepSeek navigates from '/' to '/a/chat/s/<uuid>'
  // or restores existing session state when switching to an existing chat
  function syncSessionWithCurrentUrl() {
    const urlMatch = window.location.pathname.match(/\/a\/chat\/s\/([a-zA-Z0-9_\-]+)/);
    if (urlMatch && urlMatch[1]) {
      const realUUID = urlMatch[1];
      if (realUUID !== lastRegisteredUUID) {
        lastRegisteredUUID = realUUID;
        lastObservedLength = 0;
        isCurrentlyStreaming = false;

        chrome.runtime.sendMessage({ action: 'CHECK_SESSION', sessionId: realUUID }, (res) => {
          if (res && res.exists && res.session) {
            console.log('[DeepSeek Bridge] Restored existing session from backend:', realUUID);
            applySessionFromBackend(res.session);
          } else if (lastConfiguredProjectPath) {
            console.log('[DeepSeek Bridge] URL updated to new UUID. Auto-syncing workspace with backend:', realUUID);
            chrome.runtime.sendMessage({
              action: 'CREATE_SESSION',
              sessionData: {
                session_id: realUUID,
                project_path: lastConfiguredProjectPath,
                project_name: lastConfiguredProjectName || '',
                permission_mode: activePermissionMode,
                is_worktree_enabled: currentWorktreeState.enabled
              }
            }, (created) => {
              if (created && created.success) {
                applySessionFromBackend(created);
              }
            });
          }
        });
      }
    }
  }

  window.addEventListener('popstate', syncSessionWithCurrentUrl);

  // 2. Load initial settings
  chrome.runtime.sendMessage({ action: 'GET_SETTINGS' }, (res) => {
    if (res) {
      appSettings = { ...appSettings, ...res };
      updateAllToggleUI();
      console.log('[DeepSeek Bridge] Settings loaded:', appSettings);
    }
  });

  // 3. Listen for settings changes across extension
  chrome.storage.onChanged.addListener((changes) => {
    if (changes.serverUrl) appSettings.serverUrl = changes.serverUrl.newValue;
    if (changes.autoSend !== undefined) {
      appSettings.autoSend = changes.autoSend.newValue;
      updateAllToggleUI();
    }
    if (changes.includeThinking !== undefined) appSettings.includeThinking = changes.includeThinking.newValue;
  });

  function setLocalAutoSend(val) {
    appSettings.autoSend = Boolean(val);
    chrome.storage.local.set({ autoSend: appSettings.autoSend });
    updateAllToggleUI();
  }

  // Active permission mode (manual, accept_edits, plan, bypass_permissions)
  let activePermissionMode = 'bypass_permissions';

  const MODE_METADATA = {
    'manual': { title: 'Manual', desc: 'Always ask before making changes', num: '1' },
    'accept_edits': { title: 'Accept edits', desc: 'Automatically accept all file edits', num: '2' },
    'plan': { title: 'Plan', desc: 'Create a plan before making changes', num: '3' },
    'bypass_permissions': { title: 'Bypass permissions', desc: 'Accepts all permissions', num: '4' }
  };

  chrome.storage.local.get(['permissionMode'], (res) => {
    if (res && res.permissionMode) {
      activePermissionMode = res.permissionMode;
      updateModePillUI();
    }
  });

  function updateModePillUI() {
    const label = document.getElementById('ds-bridge-mode-label');
    const btn = document.getElementById('ds-bridge-mode-btn');
    if (!label || !btn) return;

    const info = MODE_METADATA[activePermissionMode] || MODE_METADATA['bypass_permissions'];
    label.textContent = info.title;

    btn.className = 'ds-bridge-mode-pill ' + (
      activePermissionMode === 'bypass_permissions' ? 'active-bypass' :
      activePermissionMode === 'plan' ? 'active-plan' :
      activePermissionMode === 'accept_edits' ? 'active-accept' : ''
    );

    const items = document.querySelectorAll('.ds-bridge-mode-item');
    items.forEach(item => {
      const mode = item.getAttribute('data-mode');
      if (mode === activePermissionMode) {
        item.classList.add('selected');
      } else {
        item.classList.remove('selected');
      }
    });
  }

  function hashString(str) {
    let hash = 0;
    for (let i = 0; i < str.length; i++) {
      hash = ((hash << 5) - hash) + str.charCodeAt(i);
      hash |= 0;
    }
    return String(hash) + '_' + str.length;
  }

  function showToast(text, type = 'info', duration = 3500) {
    let toast = document.getElementById('ds-bridge-toast-elem');
    if (!toast) {
      toast = document.createElement('div');
      toast.id = 'ds-bridge-toast-elem';
      toast.className = 'ds-bridge-toast';
      document.body.appendChild(toast);
    }

    toast.className = `ds-bridge-toast ${type} show`;
    toast.textContent = text;

    clearTimeout(toast.__timeout);
    toast.__timeout = setTimeout(() => {
      toast.classList.remove('show');
    }, duration);
  }

  // 4. Attach System Prompt as Markdown file to DeepSeek chat
  function attachMarkdownFileToChat(filename, markdownContent) {
    if (!markdownContent) return;

    // Attach via DeepSeek's file input
    const fileInput = document.querySelector('input[type="file"]');
    if (fileInput) {
      try {
        const file = new File([markdownContent], filename, { type: 'text/markdown' });
        const dataTransfer = new DataTransfer();
        dataTransfer.items.add(file);
        fileInput.files = dataTransfer.files;
        fileInput.dispatchEvent(new Event('change', { bubbles: true }));
        fileInput.dispatchEvent(new Event('input', { bubbles: true }));
        console.log('[DeepSeek Bridge] Successfully attached file via fileInput:', filename);
      } catch (err) {
        console.error('[DeepSeek Bridge] Failed to attach file to fileInput:', err);
      }
    }

    // Populate textarea with instruction if empty
    const textarea = document.querySelector('textarea, [contenteditable="true"]');
    if (textarea) {
      const instructionText = `فایل پیوست‌شده \`${filename}\` حاوی دستورالعمل سیستم (System Prompt) و محیط پروژه است. لطفاً آن را به عنوان راهنمای قوانین پروژه و چارچوب کار مدنظر قرار بده.`;
      if (textarea.tagName === 'TEXTAREA') {
        if (!textarea.value.trim()) {
          textarea.value = instructionText;
          textarea.dispatchEvent(new Event('input', { bubbles: true }));
        }
      } else {
        if (!textarea.innerText.trim()) {
          textarea.innerText = instructionText;
          textarea.dispatchEvent(new Event('input', { bubbles: true }));
        }
      }
    }
  }

  // 5. Open Project Setup Modal Dialog for new sessions
  let activeModalSessionId = null;
  let activeModalOnConfirmed = null;

  function openProjectSetupModal(sessionId, onConfirmed) {
    activeModalSessionId = sessionId;
    activeModalOnConfirmed = onConfirmed;

    let overlay = document.getElementById('ds-bridge-modal-overlay');
    if (!overlay) {
      overlay = document.createElement('div');
      overlay.id = 'ds-bridge-modal-overlay';
      overlay.className = 'ds-bridge-modal-overlay';

      overlay.innerHTML = `
        <div class="ds-bridge-modal-box">
          <div class="ds-bridge-modal-header">
            <div class="ds-bridge-modal-title">
              <span>📁 تنظیم پروژه محلی برای این گفتگو</span>
            </div>
            <button class="ds-bridge-modal-close" id="ds-modal-close-btn">&times;</button>
          </div>
          <div class="ds-bridge-modal-body">
            <p class="ds-bridge-modal-desc">
              این گفتگو هنوز در دیتابیس ثبت نشده است. لطفاً پوشه پروژه را انتخاب کنید تا سیستم پرامپت اختصاصی تولید و به عنوان فایل <code>.md</code> به چت ضمیمه شود.
            </p>

            <input type="file" webkitdirectory directory id="ds-folder-native-picker" style="display:none;">

            <button type="button" class="ds-bridge-picker-btn" id="ds-folder-select-btn">
              <span>📂 انتخاب پوشه پروژه از کامپیوتر</span>
            </button>

            <div class="ds-bridge-form-group">
              <label class="ds-bridge-form-label">مسیر محلی پروژه (Project Path):</label>
              <input type="text" class="ds-bridge-form-input" id="ds-modal-project-path" placeholder="مثال: C:\\Users\\3ircle\\Documents\\projects\\my-app">
            </div>

            <div class="ds-bridge-form-group">
              <label class="ds-bridge-form-label">نام پروژه (اختیاری):</label>
              <input type="text" class="ds-bridge-form-input" id="ds-modal-project-name" placeholder="نام پروژه">
            </div>

            <div class="ds-bridge-worktree-toggle-box">
              <label class="ds-bridge-worktree-label">
                <input type="checkbox" id="ds-modal-worktree-toggle" checked>
                <span class="ds-bridge-worktree-title">🌿 ساخت محیط ایزوله کاری (Git Worktree)</span>
              </label>
              <p class="ds-bridge-worktree-desc">
                تغییرات فایل و دستورات در یک شاخه موقت (<code>circle/session-...</code>) به صورت ایزوله اجرا می‌شوند و تا زمان ادغام (Merge)، پوشه اصلی پروژه شما دست‌نخورده باقی می‌ماند.
              </p>
            </div>
          </div>
          <div class="ds-bridge-modal-footer">
            <button type="button" class="ds-bridge-modal-btn-cancel" id="ds-modal-cancel-btn">انصراف</button>
            <button type="button" class="ds-bridge-modal-btn-confirm" id="ds-modal-confirm-btn">
              <span>🚀 تایید و ارسال سیستم پرامپت به چت</span>
            </button>
          </div>
        </div>
      `;
      document.body.appendChild(overlay);

      const closeBtn = document.getElementById('ds-modal-close-btn');
      const cancelBtn = document.getElementById('ds-modal-cancel-btn');
      const confirmBtn = document.getElementById('ds-modal-confirm-btn');
      const folderBtn = document.getElementById('ds-folder-select-btn');
      const folderPicker = document.getElementById('ds-folder-native-picker');
      const pathInput = document.getElementById('ds-modal-project-path');
      const nameInput = document.getElementById('ds-modal-project-name');

      function closeModal() {
        overlay.classList.remove('open');
      }

      closeBtn.addEventListener('click', closeModal);
      cancelBtn.addEventListener('click', closeModal);

      folderBtn.addEventListener('click', () => {
        folderPicker.click();
      });

      folderPicker.addEventListener('change', (e) => {
        const files = e.target.files;
        if (files && files.length > 0) {
          const firstPath = files[0].webkitRelativePath || '';
          const folderName = firstPath.split('/')[0] || 'project';
          nameInput.value = folderName;
          const baseDir = lastConfiguredProjectPath
            ? lastConfiguredProjectPath.replace(/[\\/][^\\/]+$/, '')
            : '';
          pathInput.value = baseDir ? `${baseDir}\\${folderName}` : folderName;
          showToast(`پوشه "${folderName}" انتخاب شد`);
        }
      });

      confirmBtn.addEventListener('click', () => {
        const projectPath = pathInput.value.trim();
        const projectName = nameInput.value.trim() || (projectPath ? projectPath.split(/[\\/]/).filter(Boolean).pop() : 'project');

        if (!projectPath) {
          showToast('لطفاً مسیر پروژه را مشخص یا انتخاب کنید', 'error');
          pathInput.focus();
          return;
        }

        confirmBtn.disabled = true;
        confirmBtn.innerHTML = '<span>⏳ در حال تولید سیستم پرامپت...</span>';

        const isWorktreeChecked = document.getElementById('ds-modal-worktree-toggle')?.checked ?? true;

        const sessionPayload = {
          session_id: activeModalSessionId || getCurrentSessionId(),
          project_path: projectPath,
          project_name: projectName,
          permission_mode: activePermissionMode,
          is_worktree_enabled: isWorktreeChecked
        };

        chrome.runtime.sendMessage({ action: 'CREATE_SESSION', sessionData: sessionPayload }, (res) => {
          confirmBtn.disabled = false;
          confirmBtn.innerHTML = '<span>🚀 تایید و ارسال سیستم پرامپت به چت</span>';

          if (res && res.success) {
            lastConfiguredProjectPath = projectPath;
            lastConfiguredProjectName = projectName;
            currentWorktreeState = {
              enabled: Boolean(res.is_worktree_enabled),
              path: res.worktree_path || '',
              branch: res.worktree_branch || '',
              baseRef: res.base_ref || 'HEAD'
            };
            chrome.storage.local.set({
              lastProjectPath: projectPath,
              lastProjectName: projectName
            });
            updateWorktreeUI();
            injectHeaderStatusBar();
            closeModal();
            if (typeof activeModalOnConfirmed === 'function') {
              activeModalOnConfirmed(res);
            }
          } else {
            const err = (res && res.error) || 'خطا در ثبت سشن در سرور';
            showToast(`خطا: ${err}`, 'error');
          }
        });
      });
    }

    overlay.classList.add('open');
    const pathInput = document.getElementById('ds-modal-project-path');
    const nameInput = document.getElementById('ds-modal-project-name');
    if (pathInput) pathInput.value = lastConfiguredProjectPath || '';
    if (nameInput) nameInput.value = lastConfiguredProjectName || '';
  }

  // 6. Handle Auto-Send toggle activation (Checks session existence first!)
  function handleTurnOnAutoSend() {
    const sessionId = getCurrentSessionId();
    console.log('[DeepSeek Bridge] Checking session in backend:', sessionId);

    const toggleBtn = document.getElementById('ds-bridge-auto-toggle');
    const textSpan = toggleBtn?.querySelector('.ds-bridge-toggle-text');
    if (textSpan) textSpan.textContent = 'بررسی سشن...';

    chrome.runtime.sendMessage({ action: 'CHECK_SESSION', sessionId }, (res) => {
      if (res && res.exists) {
        // Session already saved in DB! Restore its state and enable auto-send
        console.log('[DeepSeek Bridge] Session already exists in DB:', res.session);
        applySessionFromBackend(res.session);
        setLocalAutoSend(true);
        const projectName = res.session?.project_name || 'ثبت‌شده';
        showToast(`✓ ارسال خودکار فعال شد (پروژه: ${projectName})`, 'success');
      } else {
        // Session is new / not in DB! Prompt user for project folder
        console.log('[DeepSeek Bridge] Session not found in DB. Opening project setup modal...');
        if (textSpan) textSpan.textContent = 'ارسال خودکار: خاموش';
        openProjectSetupModal(sessionId, (createdData) => {
          setLocalAutoSend(true);
          if (createdData && createdData.system_prompt) {
            const filename = createdData.filename || 'system_prompt.md';
            attachMarkdownFileToChat(filename, createdData.system_prompt);
          }
          showToast(`✓ سشن در دیتابیس ذخیره شد و فایل سیستم پرامپت به چت ضمیمه گردید!`, 'success', 5000);
        });
      }
    });
  }

  // 7. Send message payload to background service worker (which POSTs to localhost)
  async function dispatchMessageToServer(messageData, isManual = false) {
    if (!messageData || !messageData.message || messageData.message.trim().length === 0) {
      if (isManual) showToast('متنی برای ارسال یافت نشد', 'error');
      return;
    }

    const cleanMsg = messageData.message.trim();
    const hash = hashString(cleanMsg);

    if (!isManual && sentMessageHashes.has(hash)) {
      console.log('[DeepSeek Bridge] Message already sent, skipping duplicate hash.');
      return;
    }

    setWidgetState('busy');
    console.log('%c[DeepSeek Bridge] Sending COMPLETED message to server...', 'color: #3b82f6; font-weight: bold;', cleanMsg.substring(0, 100));

    const payload = {
      message: cleanMsg,
      thinking: messageData.thinking || null,
      role: 'assistant',
      model: messageData.model || 'deepseek',
      manual: isManual,
      url: window.location.href,
      session_id: getCurrentSessionId(),
      project_path: lastConfiguredProjectPath || '',
      timestamp: new Date().toISOString()
    };

    chrome.runtime.sendMessage({ action: 'SEND_CHAT', data: payload }, (response) => {
      if (chrome.runtime.lastError || !response || !response.success) {
        const errMsg = (response && response.error) || (chrome.runtime.lastError && chrome.runtime.lastError.message) || 'ارتباط با سرور برقرار نشد';
        console.error('[DeepSeek Bridge] Send failed:', errMsg, response);
        setWidgetState('offline');
        showToast(`خطا در ارسال به ${payload.url || 'localhost'}: ${errMsg}`, 'error', 4500);
      } else {
        console.log('%c[DeepSeek Bridge] Successfully received by server! (Status: ' + response.status + ')', 'color: #10b981; font-weight: bold;');
        sentMessageHashes.add(hash);
        latestExtractedMessage = messageData;
        setWidgetState('online');
        const preview = cleanMsg.length > 40 ? cleanMsg.substring(0, 40) + '...' : cleanMsg;
        showToast(`✓ پیام کامل به سرور ارسال شد (${preview})`, 'success');

        // Handle tool execution or approval request from backend
        if (response.data && response.data.tool_execution) {
          handleToolExecutionFromBackend(response.data.tool_execution);
        }
      }
    });
  }

  // --- Tool Execution & Approval Flow ---
  function handleToolExecutionFromBackend(toolExec) {
    if (!toolExec || !toolExec.has_tool_call) return;

    // Case 1: Tool was automatically executed by backend (bypass_permissions / safe read)
    if (toolExec.action === 'executed') {
      const toolName = (Array.isArray(toolExec.tools) && toolExec.tools.length > 0)
        ? toolExec.tools.join(', ')
        : (toolExec.tool || 'unknown');
      console.log('[DeepSeek Bridge] Tool executed automatically:', toolName);
      showToast(`⚡ ابزار "${toolName}" اجرا شد و پاسخ به چت ارسال می‌شود...`, 'success', 3000);

      setTimeout(() => {
        sendReplyToDeepSeekChat(toolExec.chat_reply);
      }, 700);
      return;
    }

    // Case 2: Tool requires user confirmation
    if (toolExec.action === 'requires_approval') {
      console.log('[DeepSeek Bridge] Tool requires approval:', toolExec.tool, toolExec.params);
      showToolApprovalCard(toolExec);
    }
  }

  // Display floating approval card for user confirmation
  function showToolApprovalCard(toolExec) {
    let card = document.getElementById('ds-bridge-tool-approval-card');
    if (card) card.remove();

    card = document.createElement('div');
    card.id = 'ds-bridge-tool-approval-card';
    card.className = 'ds-bridge-tool-approval-card';

    const approvalItems = toolExec.approval_items && toolExec.approval_items.length > 0
      ? toolExec.approval_items
      : [{ tool: toolExec.tool || 'unknown', params: toolExec.params || {}, reason: toolExec.reason || '' }];

    const toolBadge = approvalItems.map(it => it.tool).join(', ');
    const reasonText = toolExec.reason || 'اجرای این دستور نیازمند تایید شما در صفحه وب است.';

    function formatToolDetailsHtml(item) {
      const tool = item.tool || '';
      const params = item.params || {};
      if (tool === 'bash') {
        const cmd = params.command || '';
        const cwd = params.cwd ? `<div style="font-size: 10.5px; color: #94a3b8; margin-top: 4px; direction: ltr; text-align: left;">📁 CWD: <code>${escapeHtml(params.cwd)}</code></div>` : '';
        return `
          <div class="ds-bridge-tool-item-preview">
            <div class="ds-bridge-tool-cmd-box">
              <span class="ds-bridge-tool-prompt">$</span>
              <code class="ds-bridge-code-line">${escapeHtml(cmd)}</code>
            </div>
            ${cwd}
          </div>
        `;
      }
      if (tool === 'write_file' || tool === 'edit_file') {
        const fp = params.file_path || '';
        const isEdit = tool === 'edit_file';
        return `
          <div class="ds-bridge-tool-item-preview">
            <div style="font-size: 12px; color: #f1f5f9; font-weight: 500; direction: ltr; text-align: left;">
              📄 <span style="color: #60a5fa;">${isEdit ? 'ویرایش فایل' : 'نوشتن فایل'}:</span> <code>${escapeHtml(fp)}</code>
            </div>
          </div>
        `;
      }
      return `
        <div class="ds-bridge-tool-params">${escapeHtml(JSON.stringify(params, null, 2))}</div>
      `;
    }

    const itemsPreviewHtml = approvalItems.map(item => formatToolDetailsHtml(item)).join('');

    const worktreeBannerHtml = currentWorktreeState.enabled && currentWorktreeState.branch
      ? `<div class="ds-bridge-tool-worktree-banner">
           <span>🌿 محیط ایزوله فعال:</span>
           <code>${escapeHtml(currentWorktreeState.branch)}</code>
           <span style="font-size: 10.5px; color: #10b981; margin-right: auto;">(پروژه اصلی دست‌نخورده می‌ماند)</span>
         </div>`
      : '';

    card.innerHTML = `
      <div class="ds-bridge-tool-header">
        <div class="ds-bridge-tool-title">
          <span>⚡ درخواست اجرای ${approvalItems.length > 1 ? approvalItems.length + ' ابزار' : 'ابزار'}</span>
          <span class="ds-bridge-tool-badge">${escapeHtml(toolBadge)}</span>
        </div>
        <span class="ds-bridge-tool-status-tag">نیازمند تایید</span>
      </div>

      ${worktreeBannerHtml}

      <div class="ds-bridge-tool-reason">${escapeHtml(reasonText)}</div>

      <div class="ds-bridge-tool-items-container">
        ${itemsPreviewHtml}
      </div>

      <div class="ds-bridge-tool-actions">
        <button type="button" class="ds-bridge-tool-btn-approve" id="ds-tool-approve-btn">
          <span>✅ تایید و اجرا</span>
        </button>
        <button type="button" class="ds-bridge-tool-btn-deny" id="ds-tool-deny-btn">
          <span>❌ رد درخواست</span>
        </button>
      </div>
    `;

    document.body.appendChild(card);

    const approveBtn = card.querySelector('#ds-tool-approve-btn');
    const denyBtn = card.querySelector('#ds-tool-deny-btn');

    approveBtn.addEventListener('click', () => {
      approveBtn.disabled = true;
      approveBtn.innerHTML = '<span>⏳ در حال اجرا روی سیستم...</span>';
      if (denyBtn) denyBtn.disabled = true;

      const sessionId = getCurrentSessionId();
      const toolsToRun = approvalItems.map(it => ({
        approval_id: it.approval_id,
        tool: it.tool,
        params: it.params
      }));

      chrome.runtime.sendMessage({
        action: 'EXECUTE_TOOL',
        toolData: {
          tools: toolsToRun,
          session_id: sessionId,
          project_path: lastConfiguredProjectPath || ''
        }
      }, (res) => {
        card.remove();

        // Assemble previous outputs (if any tools executed automatically earlier in this turn)
        const prevBlocks = (toolExec.executed_so_far || []).map(item => {
          const resObj = item.result && typeof item.result === 'object'
            ? { tool: item.tool, ...item.result }
            : { tool: item.tool, success: false, error: 'Missing result' };
          const blk = { tool_result: resObj };
          return "```json\n" + JSON.stringify(blk, null, 2) + "\n```";
        });

        if (res && res.chat_reply) {
          showToast(`✓ ابزارها با موفقیت اجرا شدند`, 'success');
          const combined = [...prevBlocks, res.chat_reply].filter(Boolean).join("\n\n");
          sendReplyToDeepSeekChat(combined);
        } else if (res && res.success) {
          showToast(`✓ ابزار "${toolBadge}" اجرا شد`, 'success');
          const replyDict = {
            tool_result: {
              tool: toolBadge,
              success: res.success,
              output: res.output,
              error: res.error
            }
          };
          const chatReply = "```json\n" + JSON.stringify(replyDict, null, 2) + "\n```";
          const combined = [...prevBlocks, chatReply].filter(Boolean).join("\n\n");
          sendReplyToDeepSeekChat(combined);
        } else {
          const err = (res && res.error) || 'خطا در اجرا';
          showToast(`خطا در اجرای ابزار: ${err}`, 'error');
          const replyBlocks = approvalItems.map(it => {
            const replyDict = {
              tool_result: {
                tool: it.tool,
                success: false,
                error: err
              }
            };
            return "```json\n" + JSON.stringify(replyDict, null, 2) + "\n```";
          });
          const combined = [...prevBlocks, ...replyBlocks].filter(Boolean).join("\n\n");
          sendReplyToDeepSeekChat(combined);
        }
      });
    });

    denyBtn.addEventListener('click', () => {
      card.remove();
      showToast(`درخواست اجرای ابزار توسط شما رد شد`, 'info');

      const prevBlocks = (toolExec.executed_so_far || []).map(item => {
        const resObj = item.result && typeof item.result === 'object'
          ? { tool: item.tool, ...item.result }
          : { tool: item.tool, success: false, error: 'Missing result' };
        const blk = { tool_result: resObj };
        return "```json\n" + JSON.stringify(blk, null, 2) + "\n```";
      });

      const replyBlocks = approvalItems.map(it => {
        const replyDict = {
          tool_result: {
            tool: it.tool,
            success: false,
            error: "Permission Denied: User rejected tool execution request in the web UI."
          }
        };
        return "```json\n" + JSON.stringify(replyDict, null, 2) + "\n```";
      });

      const combined = [...prevBlocks, ...replyBlocks].filter(Boolean).join("\n\n");
      sendReplyToDeepSeekChat(combined);
    });
  }

  // Programmatically types a response into DeepSeek textarea and clicks the Send button
  function sendReplyToDeepSeekChat(text) {
    if (!text) return;

    const textarea = document.querySelector('textarea, [contenteditable="true"]');
    if (!textarea) {
      console.warn('[DeepSeek Bridge] Textarea not found in DOM');
      return;
    }

    if (textarea.tagName === 'TEXTAREA') {
      const nativeSetter = Object.getOwnPropertyDescriptor(window.HTMLTextAreaElement.prototype, 'value')?.set;
      if (nativeSetter) {
        nativeSetter.call(textarea, text);
      } else {
        textarea.value = text;
      }
      textarea.dispatchEvent(new Event('input', { bubbles: true }));
      textarea.dispatchEvent(new Event('change', { bubbles: true }));
    } else {
      textarea.innerText = text;
      textarea.dispatchEvent(new Event('input', { bubbles: true }));
    }

    // Wait 500ms for DeepSeek reactive button state to enable, then click Send!
    setTimeout(() => {
      const allButtons = document.querySelectorAll('button');
      let sendBtn = null;

      for (const btn of allButtons) {
        const aria = (btn.getAttribute('aria-label') || '').toLowerCase();
        const title = (btn.getAttribute('title') || '').toLowerCase();
        if (aria.includes('send') || title.includes('send') || aria.includes('ارسال')) {
          sendBtn = btn;
          break;
        }
        // Check for round action button in bottom-right with SVG
        if (!btn.id.includes('ds-bridge') && btn.querySelector('svg') && !btn.querySelector('input[type="file"]')) {
          const rect = btn.getBoundingClientRect();
          if (rect.width <= 44 && rect.height <= 44 && rect.top > window.innerHeight * 0.4) {
            sendBtn = btn;
          }
        }
      }

      if (sendBtn && !sendBtn.disabled) {
        console.log('[DeepSeek Bridge] Triggering send button for tool response:', sendBtn);
        sendBtn.click();
      } else {
        textarea.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', code: 'Enter', keyCode: 13, bubbles: true }));
      }
    }, 500);
  }

  function escapeHtml(str) {
    return String(str)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }

  // 8. Stream intercept from inject.js (Network layer)
  window.addEventListener('message', (event) => {
    if (event.source !== window || event.origin !== window.location.origin || !event.data) return;

    if (event.data.type === 'DEEPSEEK_BRIDGE_STREAM_COMPLETE') {
      const payload = event.data.payload;
      console.log('[DeepSeek Bridge] Network SSE stream completed.');
      if (payload && payload.message) {
        latestExtractedMessage = payload;
        if (appSettings.autoSend) {
          setTimeout(() => {
            if (!isGeneratingActive()) {
              dispatchMessageToServer(payload, false);
            }
          }, 500);
        }
      }
    }
  });

  // --- Generation & Completion Detection ---

  function isGeneratingActive() {
    const buttons = document.querySelectorAll('button, div[role="button"]');
    for (const b of buttons) {
      const aria = (b.getAttribute('aria-label') || '').toLowerCase();
      const txt = (b.textContent || '').toLowerCase();
      if (aria.includes('stop') || txt.includes('stop') || txt.includes('توقف') || txt.includes('停止')) {
        return true;
      }
      if (b.querySelector('svg rect')) {
        return true;
      }
    }

    if (document.querySelector('.ds-cursor, [class*="ds-cursor"], [class*="blinking-cursor"]')) {
      return true;
    }

    return false;
  }

  function isMessageFullyCompleted(container) {
    if (!container) return false;

    if (isGeneratingActive()) {
      return false;
    }

    const copyBtn = container.querySelector('[aria-label*="Copy"], [aria-label*="کپی"], [title*="Copy"], [title*="کپی"], svg[class*="copy"]');
    if (copyBtn) {
      return true;
    }

    const actionGroup = container.querySelector('[class*="action"], [class*="tool"], [class*="operate"], [class*="button-group"]');
    if (actionGroup && actionGroup.children.length >= 2) {
      return true;
    }

    return false;
  }

  function extractAssistantMessage(container) {
    if (!container) return null;

    const mdEl = container.matches('.ds-markdown, [class*="ds-markdown"], [class*="markdown"], [class*="prose"]')
      ? container
      : container.querySelector('.ds-markdown, [class*="ds-markdown"], [class*="markdown"], [class*="prose"]');

    let thinking = null;
    const thinkEl = container.querySelector('[class*="ds-think"], [class*="think"], details, [class*="reasoning"]');
    if (thinkEl) {
      thinking = thinkEl.innerText.trim();
    }

    let messageText = '';
    if (mdEl) {
      const clone = mdEl.cloneNode(true);
      const innerThink = clone.querySelector('[class*="ds-think"], [class*="think"], details, [class*="reasoning"]');
      if (innerThink) innerThink.remove();
      clone.querySelectorAll('.ds-bridge-msg-btn').forEach(el => el.remove());
      // Remove Claude Code UI tool cards from extracted text
      clone.querySelectorAll('.ds-claude-tool-card, .ds-claude-result-card').forEach(el => el.remove());
      // Unhide raw JSON sources so innerText extracts the full original JSON
      clone.querySelectorAll('.ds-claude-raw-source').forEach(el => {
        el.style.display = '';
        el.classList.remove('ds-claude-raw-source');
      });
      messageText = clone.innerText.trim();
    } else {
      const clone = container.cloneNode(true);
      clone.querySelectorAll('.ds-bridge-msg-btn').forEach(el => el.remove());
      clone.querySelectorAll('.ds-claude-tool-card, .ds-claude-result-card').forEach(el => el.remove());
      clone.querySelectorAll('.ds-claude-raw-source').forEach(el => {
        el.style.display = '';
        el.classList.remove('ds-claude-raw-source');
      });
      messageText = clone.innerText.trim();
    }

    if (!messageText) return null;

    return {
      message: messageText,
      thinking: thinking,
      role: 'assistant',
      source: 'dom'
    };
  }

  function getAllAssistantContainers() {
    const mdElements = document.querySelectorAll('.ds-markdown, [class*="ds-markdown"], [class*="markdown"], [class*="prose"]');
    const list = [];

    mdElements.forEach(md => {
      const wrapper = md.closest('[class*="message"], [class*="chat-item"], [class*="talk-item"]') || md.parentElement || md;
      if (!list.includes(wrapper)) {
        list.push(wrapper);
      }
    });

    if (list.length === 0) {
      const potentialItems = document.querySelectorAll('[class*="message"], [class*="talk"]');
      potentialItems.forEach(item => {
        const className = item.className || '';
        if (!className.includes('user') && item.innerText.trim().length > 0) {
          list.push(item);
        }
      });
    }

    return list;
  }

  // --- Input Bar Pill Toggle (beside DeepThink / Search) ---
  function injectInputToolbarToggle() {
    const existingToggle = document.getElementById('ds-bridge-auto-toggle');
    if (existingToggle) {
      if (appSettings.autoSend && !existingToggle.classList.contains('active')) {
        existingToggle.classList.add('active');
        const text = existingToggle.querySelector('.ds-bridge-toggle-text');
        if (text) text.textContent = 'ارسال خودکار: روشن';
      } else if (!appSettings.autoSend && existingToggle.classList.contains('active')) {
        existingToggle.classList.remove('active');
        const text = existingToggle.querySelector('.ds-bridge-toggle-text');
        if (text) text.textContent = 'ارسال خودکار: خاموش';
      }
      return;
    }

    let searchEl = null;
    let deepThinkEl = null;

    const allCandidates = document.querySelectorAll('button, div[role="button"], span');
    for (const el of allCandidates) {
      const txt = (el.textContent || '').trim();
      if (!searchEl && (txt === 'Search' || txt.startsWith('Search'))) {
        searchEl = el.closest('button') || el.closest('[role="button"]') || el;
      }
      if (!deepThinkEl && (txt === 'DeepThink' || txt.startsWith('DeepThink'))) {
        deepThinkEl = el.closest('button') || el.closest('[role="button"]') || el;
      }
      if (searchEl && deepThinkEl) break;
    }

    let targetToolbar = null;
    let insertAfterPill = null;

    if (searchEl && deepThinkEl) {
      let curr = searchEl;
      while (curr && curr.parentElement && !curr.parentElement.contains(deepThinkEl)) {
        curr = curr.parentElement;
      }
      if (curr && curr.parentElement) {
        targetToolbar = curr.parentElement;
        insertAfterPill = curr;
      }
    } else if (searchEl || deepThinkEl) {
      const ref = searchEl || deepThinkEl;
      let curr = ref;
      while (curr && curr.parentElement && curr.parentElement !== document.body && curr.parentElement.children.length === 1) {
        curr = curr.parentElement;
      }
      if (curr && curr.parentElement) {
        targetToolbar = curr.parentElement;
        insertAfterPill = curr;
      }
    }

    if (!targetToolbar) {
      const textarea = document.querySelector('textarea, [contenteditable="true"]');
      if (textarea) {
        const form = textarea.closest('form') || textarea.parentElement?.parentElement;
        if (form) {
          const row = form.querySelector('[class*="tool"], [class*="footer"], [class*="action"], [class*="bottom"]');
          if (row) targetToolbar = row;
        }
      }
    }

    if (!targetToolbar) return;

    const toggleBtn = document.createElement('button');
    toggleBtn.id = 'ds-bridge-auto-toggle';
    toggleBtn.className = 'ds-bridge-pill-toggle ' + (appSettings.autoSend ? 'active' : '');
    toggleBtn.type = 'button';
    toggleBtn.title = 'ارسال خودکار پیام‌های کامل شده به localhost:8000/chat/ (کلیک برای تغییر)';

    toggleBtn.innerHTML = `
      <svg class="ds-bridge-pill-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
        <polygon points="13 2 3 14 12 14 11 22 21 10 12 10 13 2"></polygon>
      </svg>
      <span class="ds-bridge-toggle-text">${appSettings.autoSend ? 'ارسال خودکار: روشن' : 'ارسال خودکار: خاموش'}</span>
      <span class="ds-bridge-pill-dot"></span>
    `;

    toggleBtn.addEventListener('click', (e) => {
      e.preventDefault();
      e.stopPropagation();

      if (!appSettings.autoSend) {
        // Turning ON: check if session exists in DB or prompt for project folder!
        handleTurnOnAutoSend();
      } else {
        // Turning OFF
        setLocalAutoSend(false);
        showToast('ارسال خودکار پیام‌ها غیرفعال شد', 'info');
      }
    });

    if (insertAfterPill && insertAfterPill.nextSibling) {
      targetToolbar.insertBefore(toggleBtn, insertAfterPill.nextSibling);
    } else {
      targetToolbar.appendChild(toggleBtn);
    }

    // Inject Permission Mode pill right next to toggleBtn
    injectPermissionModePill(targetToolbar, toggleBtn);

    // Inject Isolated Worktree pill next to permission mode pill
    injectWorktreePill(targetToolbar, document.getElementById('ds-bridge-mode-wrapper') || toggleBtn);

    console.log('[DeepSeek Bridge] Injected Auto-Send pill toggle in DeepSeek toolbar!');
  }

  // --- Permission Mode Pill & Popover Menu ---
  function injectPermissionModePill(targetToolbar, insertAfterEl) {
    if (document.getElementById('ds-bridge-mode-wrapper')) {
      updateModePillUI();
      return;
    }

    const wrapper = document.createElement('div');
    wrapper.id = 'ds-bridge-mode-wrapper';
    wrapper.className = 'ds-bridge-mode-wrapper';

    const info = MODE_METADATA[activePermissionMode] || MODE_METADATA['bypass_permissions'];

    wrapper.innerHTML = `
      <button type="button" class="ds-bridge-mode-pill active-bypass" id="ds-bridge-mode-btn" title="حالت سطح دسترسی اجرای ابزارها (کلیک برای انتخاب)">
        <span class="ds-bridge-mode-label" id="ds-bridge-mode-label">${info.title}</span>
        <span style="font-size: 10px; opacity: 0.7;">▾</span>
      </button>
    `;

    // Create popover directly in document.body to prevent clipping by parent overflow:hidden
    let popover = document.getElementById('ds-bridge-mode-popover');
    if (!popover) {
      popover = document.createElement('div');
      popover.id = 'ds-bridge-mode-popover';
      popover.className = 'ds-bridge-mode-popover';

      popover.innerHTML = `
        <div class="ds-bridge-mode-header">Mode</div>

        <div class="ds-bridge-mode-item" data-mode="manual">
          <div class="ds-bridge-mode-item-left">
            <span class="ds-bridge-mode-item-title">Manual</span>
            <span class="ds-bridge-mode-item-desc">Always ask before making changes</span>
          </div>
          <div class="ds-bridge-mode-item-right">
            <span class="ds-bridge-mode-check">✓</span>
            <span class="ds-bridge-mode-num">1</span>
          </div>
        </div>

        <div class="ds-bridge-mode-item" data-mode="accept_edits">
          <div class="ds-bridge-mode-item-left">
            <span class="ds-bridge-mode-item-title">Accept edits</span>
            <span class="ds-bridge-mode-item-desc">Automatically accept all file edits</span>
          </div>
          <div class="ds-bridge-mode-item-right">
            <span class="ds-bridge-mode-check">✓</span>
            <span class="ds-bridge-mode-num">2</span>
          </div>
        </div>

        <div class="ds-bridge-mode-item" data-mode="plan">
          <div class="ds-bridge-mode-item-left">
            <span class="ds-bridge-mode-item-title">Plan</span>
            <span class="ds-bridge-mode-item-desc">Create a plan before making changes</span>
          </div>
          <div class="ds-bridge-mode-item-right">
            <span class="ds-bridge-mode-check">✓</span>
            <span class="ds-bridge-mode-num">3</span>
          </div>
        </div>

        <div class="ds-bridge-mode-item selected" data-mode="bypass_permissions">
          <div class="ds-bridge-mode-item-left">
            <span class="ds-bridge-mode-item-title">Bypass permissions</span>
            <span class="ds-bridge-mode-item-desc">Accepts all permissions</span>
          </div>
          <div class="ds-bridge-mode-item-right">
            <span class="ds-bridge-mode-check">✓</span>
            <span class="ds-bridge-mode-num">4</span>
          </div>
        </div>
      `;
      document.body.appendChild(popover);
    }

    if (insertAfterEl && insertAfterEl.nextSibling) {
      targetToolbar.insertBefore(wrapper, insertAfterEl.nextSibling);
    } else {
      targetToolbar.appendChild(wrapper);
    }

    const modeBtn = wrapper.querySelector('#ds-bridge-mode-btn');

    function positionPopover() {
      if (!modeBtn) return;
      const rect = modeBtn.getBoundingClientRect();
      const popoverWidth = 280;
      let left = rect.left;
      if (left + popoverWidth > window.innerWidth - 16) {
        left = window.innerWidth - popoverWidth - 16;
      }
      popover.style.left = `${Math.max(12, left)}px`;
      popover.style.bottom = `${window.innerHeight - rect.top + 8}px`;
    }

    modeBtn.addEventListener('click', (e) => {
      e.preventDefault();
      e.stopPropagation();
      const willOpen = !popover.classList.contains('open');
      if (willOpen) {
        positionPopover();
        popover.classList.add('open');
      } else {
        popover.classList.remove('open');
      }
    });

    document.addEventListener('click', (e) => {
      if (!wrapper.contains(e.target) && !popover.contains(e.target)) {
        popover.classList.remove('open');
      }
    });

    window.addEventListener('resize', () => {
      if (popover.classList.contains('open')) {
        positionPopover();
      }
    });

    window.addEventListener('scroll', () => {
      if (popover.classList.contains('open')) {
        positionPopover();
      }
    }, true);

    const items = popover.querySelectorAll('.ds-bridge-mode-item');
    items.forEach(item => {
      item.addEventListener('click', (e) => {
        e.stopPropagation();
        const selectedMode = item.getAttribute('data-mode');
        activePermissionMode = selectedMode;
        chrome.storage.local.set({ permissionMode: selectedMode });
        updateModePillUI();
        popover.classList.remove('open');

        const sessionId = getCurrentSessionId();
        chrome.runtime.sendMessage({
          action: 'SET_SESSION_MODE',
          sessionId: sessionId,
          mode: selectedMode
        });

        const selectedInfo = MODE_METADATA[selectedMode] || { title: selectedMode, desc: '' };
        showToast(`سطح دسترسی: ${selectedInfo.title} (${selectedInfo.desc})`);
      });
    });

    updateModePillUI();
    console.log('[DeepSeek Bridge] Injected Permission Mode pill dropdown into DeepSeek toolbar!');
  }

  // --- Isolated Git Worktree Pill & Management Popover ---
  function injectWorktreePill(targetToolbar, insertAfterEl) {
    if (document.getElementById('ds-bridge-worktree-wrapper')) {
      updateWorktreeUI();
      return;
    }

    const wrapper = document.createElement('div');
    wrapper.id = 'ds-bridge-worktree-wrapper';
    wrapper.className = 'ds-bridge-worktree-wrapper';
    wrapper.style.display = currentWorktreeState.enabled ? 'inline-flex' : 'none';

    wrapper.innerHTML = `
      <button type="button" class="ds-bridge-worktree-pill" id="ds-bridge-worktree-btn" title="مدیریت محیط ایزوله Git Worktree (کلیک برای مشاهده تغییرات یا ادغام)">
        <span class="ds-bridge-worktree-icon">🌿</span>
        <span class="ds-bridge-worktree-branch" id="ds-bridge-worktree-label">${escapeHtml(currentWorktreeState.branch || 'Worktree')}</span>
        <span style="font-size: 10px; opacity: 0.7;">▾</span>
      </button>
    `;

    // Worktree Popover Menu
    let popover = document.getElementById('ds-bridge-worktree-popover');
    if (!popover) {
      popover = document.createElement('div');
      popover.id = 'ds-bridge-worktree-popover';
      popover.className = 'ds-bridge-worktree-popover';

      popover.innerHTML = `
        <div class="ds-bridge-worktree-pop-header">
          <div class="ds-bridge-worktree-pop-title">🌿 محیط ایزوله کاری (Git Worktree)</div>
          <div class="ds-bridge-worktree-pop-branch" id="ds-wt-pop-branch">شاخه: ${escapeHtml(currentWorktreeState.branch || '')}</div>
        </div>
        <div class="ds-bridge-worktree-pop-status" id="ds-wt-pop-status">
          در حال بررسی تغییرات...
        </div>
        <div class="ds-bridge-worktree-pop-actions">
          <button type="button" class="ds-bridge-wt-action-btn view-diff" id="ds-wt-diff-btn">
            <span>🔍 مشاهده تغییرات (Diff)</span>
          </button>
          <button type="button" class="ds-bridge-wt-action-btn merge" id="ds-wt-merge-btn">
            <span>🔀 ادغام در پروژه اصلی (Merge)</span>
          </button>
          <button type="button" class="ds-bridge-wt-action-btn discard" id="ds-wt-discard-btn">
            <span>🗑️ لغو و پاکسازی ورک‌تری</span>
          </button>
        </div>
      `;
      document.body.appendChild(popover);
    }

    if (insertAfterEl && insertAfterEl.nextSibling) {
      targetToolbar.insertBefore(wrapper, insertAfterEl.nextSibling);
    } else {
      targetToolbar.appendChild(wrapper);
    }

    const wtBtn = wrapper.querySelector('#ds-bridge-worktree-btn');

    function positionWtPopover() {
      if (!wtBtn) return;
      const rect = wtBtn.getBoundingClientRect();
      const popoverWidth = 300;
      let left = rect.left;
      if (left + popoverWidth > window.innerWidth - 16) {
        left = window.innerWidth - popoverWidth - 16;
      }
      popover.style.left = `${Math.max(12, left)}px`;
      popover.style.bottom = `${window.innerHeight - rect.top + 8}px`;
    }

    wtBtn.addEventListener('click', (e) => {
      e.preventDefault();
      e.stopPropagation();
      const willOpen = !popover.classList.contains('open');
      if (willOpen) {
        positionWtPopover();
        refreshWorktreePopoverStatus();
        popover.classList.add('open');
      } else {
        popover.classList.remove('open');
      }
    });

    document.addEventListener('click', (e) => {
      if (!wrapper.contains(e.target) && !popover.contains(e.target)) {
        popover.classList.remove('open');
      }
    });

    // Action handlers inside Worktree Popover
    popover.querySelector('#ds-wt-diff-btn')?.addEventListener('click', (e) => {
      e.stopPropagation();
      popover.classList.remove('open');
      openWorktreeDiffModal();
    });

    popover.querySelector('#ds-wt-merge-btn')?.addEventListener('click', (e) => {
      e.stopPropagation();
      popover.classList.remove('open');
      handleWorktreeMerge();
    });

    popover.querySelector('#ds-wt-discard-btn')?.addEventListener('click', (e) => {
      e.stopPropagation();
      popover.classList.remove('open');
      handleWorktreeDiscard();
    });

    updateWorktreeUI();
  }

  function updateWorktreeUI() {
    const wrapper = document.getElementById('ds-bridge-worktree-wrapper');
    const label = document.getElementById('ds-bridge-worktree-label');
    const branchDisplay = document.getElementById('ds-wt-pop-branch');
    if (!wrapper) return;

    if (currentWorktreeState.enabled && currentWorktreeState.branch) {
      wrapper.style.display = 'inline-flex';
      if (label) label.textContent = currentWorktreeState.branch;
      if (branchDisplay) branchDisplay.textContent = `شاخه: ${currentWorktreeState.branch}`;
    } else {
      wrapper.style.display = 'none';
    }
  }

  function refreshWorktreePopoverStatus() {
    const statusBox = document.getElementById('ds-wt-pop-status');
    if (!statusBox) return;
    statusBox.textContent = 'در حال بررسی تغییرات...';

    const sessionId = getCurrentSessionId();
    chrome.runtime.sendMessage({ action: 'GET_WORKTREE_STATUS', sessionId }, (res) => {
      if (!res || !res.is_git) {
        statusBox.innerHTML = '<span style="color: #ef4444;">مخزن گیت یافت نشد.</span>';
        return;
      }
      if (!res.is_worktree_active) {
        statusBox.innerHTML = '<span style="color: #94a3b8;">ورک‌تری فعالی روی دیسک نیست.</span>';
        return;
      }
      const uncommittedCount = (res.uncommitted_files || []).length;
      const statText = res.shortstat || (uncommittedCount ? `${uncommittedCount} فایل تغییر یافته` : 'بدون تغییر');
      const commitsAhead = Number(res.commits_ahead) || 0;
      statusBox.innerHTML = `
        <div style="font-size: 11.5px; color: #cbd5e1;">📊 وضعیت: <strong>${escapeHtml(statText)}</strong></div>
        <div style="font-size: 10.5px; color: #94a3b8; margin-top: 3px;">کامیت‌ها جلوتر از پایه: ${commitsAhead}</div>
      `;
    });
  }

  function openWorktreeDiffModal() {
    let overlay = document.getElementById('ds-bridge-diff-modal-overlay');
    if (!overlay) {
      overlay = document.createElement('div');
      overlay.id = 'ds-bridge-diff-modal-overlay';
      overlay.className = 'ds-bridge-modal-overlay';
      overlay.innerHTML = `
        <div class="ds-bridge-modal-box ds-bridge-diff-modal-box">
          <div class="ds-bridge-modal-header">
            <div class="ds-bridge-modal-title">
              <span>🔍 تغییرات محیط ایزوله (Diff)</span>
            </div>
            <button class="ds-bridge-modal-close" id="ds-diff-modal-close-btn">&times;</button>
          </div>
          <div class="ds-bridge-modal-body">
            <div class="ds-bridge-diff-container" id="ds-diff-content-box">
              در حال دریافت تغییرات...
            </div>
          </div>
          <div class="ds-bridge-modal-footer">
            <button type="button" class="ds-bridge-modal-btn-cancel" id="ds-diff-modal-done-btn">بستن</button>
          </div>
        </div>
      `;
      document.body.appendChild(overlay);

      overlay.querySelector('#ds-diff-modal-close-btn')?.addEventListener('click', () => overlay.classList.remove('open'));
      overlay.querySelector('#ds-diff-modal-done-btn')?.addEventListener('click', () => overlay.classList.remove('open'));
    }

    const diffBox = document.getElementById('ds-diff-content-box');
    if (diffBox) diffBox.textContent = 'در حال دریافت تغییرات از ورک‌تری...';
    overlay.classList.add('open');

    const sessionId = getCurrentSessionId();
    chrome.runtime.sendMessage({ action: 'GET_WORKTREE_DIFF', sessionId }, (res) => {
      if (res && res.success && res.diff) {
        diffBox.textContent = res.diff;
      } else if (res && res.success && !res.diff) {
        diffBox.innerHTML = '<span style="color: #10b981;">هنوز تغییری در ورک‌تری ایجاد نشده است (کدها با شاخه اصلی یکسان است).</span>';
      } else {
        diffBox.textContent = (res && res.error) || 'خطا در دریافت diff.';
      }
    });
  }

  function handleWorktreeMerge() {
    const commitMsg = prompt('عنوان کامیت برای ادغام (Squash Merge) در پروژه اصلی:', `Merge changes from session ${getCurrentSessionId().substring(0, 8)}`);
    if (commitMsg === null) return; // User cancelled

    showToast('⏳ در حال ادغام تغییرات ورک‌تری در پروژه اصلی...', 'info', 4000);
    const sessionId = getCurrentSessionId();
    chrome.runtime.sendMessage({
      action: 'MERGE_WORKTREE',
      sessionId,
      mergeData: { strategy: 'squash', commit_message: commitMsg }
    }, (res) => {
      if (res && res.success) {
        currentWorktreeState.enabled = false;
        updateWorktreeUI();
        showToast(`✓ تغییرات با موفقیت در شاخه اصلی ادغام شد و ورک‌تری پاکسازی گردید!`, 'success', 6000);
      } else {
        showToast(`خطا در ادغام: ${(res && res.error) || 'نامشخص'}`, 'error', 6000);
      }
    });
  }

  function handleWorktreeDiscard() {
    const confirmed = confirm('آیا مطمئن هستید که می‌خواهید تمام تغییرات ایزوله این ورک‌تری را دور بریزید؟ این عملیات غیرقابل بازگشت است.');
    if (!confirmed) return;

    showToast('⏳ در حال پاکسازی ورک‌تری...', 'info');
    const sessionId = getCurrentSessionId();
    chrome.runtime.sendMessage({ action: 'DISCARD_WORKTREE', sessionId }, (res) => {
      if (res && res.success) {
        currentWorktreeState.enabled = false;
        updateWorktreeUI();
        showToast('✓ ورک‌تری با موفقیت پاکسازی و لغو شد', 'info');
      } else {
        showToast(`خطا در پاکسازی: ${(res && res.error) || 'نامشخص'}`, 'error');
      }
    });
  }

  function updateAllToggleUI() {
    const pillToggle = document.getElementById('ds-bridge-auto-toggle');
    if (pillToggle) {
      pillToggle.className = 'ds-bridge-pill-toggle ' + (appSettings.autoSend ? 'active' : '');
      const textSpan = pillToggle.querySelector('.ds-bridge-toggle-text');
      if (textSpan) {
        textSpan.textContent = appSettings.autoSend ? 'ارسال خودکار: روشن' : 'ارسال خودکار: خاموش';
      }
    }
    const autoCheckbox = document.getElementById('ds-bridge-auto-checkbox');
    if (autoCheckbox) {
      autoCheckbox.checked = appSettings.autoSend;
    }
    updateWidgetStatus();
  }

  // --- Manual In-Message Button ---
  function injectMessageButtons() {
    const containers = getAllAssistantContainers();

    containers.forEach((container) => {
      if (container.querySelector('.ds-bridge-msg-btn')) return;

      const btn = document.createElement('button');
      btn.className = 'ds-bridge-msg-btn';
      btn.type = 'button';
      btn.innerHTML = '🚀 ارسال به localhost';
      btn.title = 'ارسال دستی این پیام به localhost:8000/chat/';

      btn.addEventListener('click', (e) => {
        e.preventDefault();
        e.stopPropagation();

        const data = extractAssistantMessage(container);
        if (!data || !data.message) {
          showToast('متن پیام استخراج نشد', 'error');
          return;
        }

        btn.disabled = true;
        btn.innerHTML = '⏳ در حال ارسال...';

        const manualPayload = {
          ...data,
          manual: true,
          url: window.location.href,
          session_id: getCurrentSessionId(),
          project_path: lastConfiguredProjectPath || '',
          timestamp: new Date().toISOString()
        };

        chrome.runtime.sendMessage({ action: 'SEND_CHAT', data: manualPayload }, (res) => {
          btn.disabled = false;
          if (res && res.success) {
            btn.className = 'ds-bridge-msg-btn success';
            btn.innerHTML = '✓ ارسال شد';
            showToast('پیام به سرور ارسال شد', 'success');
            if (res.data && res.data.tool_execution) {
              handleToolExecutionFromBackend(res.data.tool_execution);
            }
            setTimeout(() => {
              btn.className = 'ds-bridge-msg-btn';
              btn.innerHTML = '🚀 ارسال به localhost';
            }, 3000);
          } else {
            btn.className = 'ds-bridge-msg-btn error';
            btn.innerHTML = '✗ خطا';
            const err = (res && res.error) || 'سرور پاسخ نداد';
            showToast(`خطا: ${err}`, 'error');
            setTimeout(() => {
              btn.className = 'ds-bridge-msg-btn';
              btn.innerHTML = '🚀 ارسال مجدد';
            }, 3000);
          }
        });
      });

      const targetBar = container.querySelector('[class*="action"], [class*="tool"], [class*="operate"], [class*="footer"]') ||
                        container.querySelector('button')?.parentElement;

      if (targetBar) {
        targetBar.appendChild(btn);
      } else {
        container.appendChild(btn);
      }
    });
  }

  // ==========================================================================
  // Claude Code Desktop UI Transformer for DeepSeek Chat
  // ==========================================================================

  function extractJsonObjects(text) {
    if (!text || typeof text !== 'string') return [];
    const objects = [];

    // 1. Try finding ```json ... ``` or ``` ... ``` blocks
    const fenceRegex = /```(?:json)?\s*([\s\S]*?)\s*```/gi;
    let match;
    while ((match = fenceRegex.exec(text)) !== null) {
      const code = match[1].trim();
      try {
        const obj = JSON.parse(code);
        if (obj && typeof obj === 'object') {
          objects.push(obj);
        }
      } catch (e) {
        objects.push(...extractBalancedJson(code));
      }
    }

    if (objects.length > 0) return objects;
    return extractBalancedJson(text);
  }

  function extractBalancedJson(text) {
    const list = [];
    if (!text) return list;
    let i = 0;
    const n = text.length;

    while (i < n) {
      if (text[i] === '{') {
        let depth = 0;
        let inString = false;
        let escape = false;
        let start = i;

        for (let j = start; j < n; j++) {
          const char = text[j];

          if (escape) {
            escape = false;
            continue;
          }

          if (char === '\\' && inString) {
            escape = true;
            continue;
          }

          if (char === '"') {
            inString = !inString;
            continue;
          }

          if (!inString) {
            if (char === '{') {
              depth++;
            } else if (char === '}') {
              depth--;
              if (depth === 0) {
                const candidate = text.substring(start, j + 1);
                try {
                  const parsed = JSON.parse(candidate);
                  if (parsed && typeof parsed === 'object') {
                    list.push(parsed);
                    i = j;
                  }
                } catch (err) {}
                break;
              }
            }
          }
        }
      }
      i++;
    }
    return list;
  }

  // Transform Assistant Tool Calls (Raw JSON -> Sleek Claude Code Tool Card)
  function transformAssistantToolCalls() {
    const codeBlocks = document.querySelectorAll('.md-code-block:not([data-claude-transformed]), .ds-markdown pre:not([data-claude-transformed])');

    codeBlocks.forEach(block => {
      if (block.closest('.ds-claude-tool-card') || block.closest('.ds-claude-result-card')) return;
      if (block.closest('.fbb737a4')) return; // ignore user message code blocks
      if (block.tagName === 'PRE' && block.closest('.md-code-block')) return;

      const text = block.innerText || '';
      if (!text.includes('"tool"') || text.includes('"tool_result"')) return;

      const jsonObjs = extractJsonObjects(text);
      const toolCalls = jsonObjs.filter(obj => obj && typeof obj.tool === 'string');
      if (toolCalls.length === 0) return;

      const targetElementToHide = block.closest('.md-code-block') || block;
      targetElementToHide.setAttribute('data-claude-transformed', 'true');
      targetElementToHide.classList.add('ds-claude-raw-source');

      toolCalls.forEach(call => {
        const card = createClaudeToolCallCard(call, text);
        if (targetElementToHide.parentElement) {
          targetElementToHide.parentElement.insertBefore(card, targetElementToHide);
        }
      });
    });
  }

  function createClaudeToolCallCard(call, rawText) {
    const card = document.createElement('div');
    const tool = (call.tool || '').toLowerCase().trim();
    const params = call.params || {};

    card.className = 'ds-claude-tool-card';
    card.setAttribute('data-tool', tool);

    let icon = '⚡';
    let action = 'Tool';
    let target = '';

    if (tool === 'bash') {
      icon = '💻';
      action = 'Run';
      target = params.command || 'bash command';
    } else if (tool === 'read_file') {
      icon = '📄';
      action = 'Read';
      target = params.file_path || '';
    } else if (tool === 'write_file') {
      icon = '📝';
      action = 'Write';
      target = params.file_path || '';
    } else if (tool === 'edit_file') {
      icon = '✏️';
      action = 'Edit';
      target = params.file_path || '';
    } else if (tool === 'list_dir') {
      icon = '📁';
      action = 'List';
      target = params.path || '.';
      if (params.recursive) target += ' (recursive)';
    } else {
      action = tool;
      target = Object.values(params).filter(v => typeof v === 'string').join(', ') || '';
    }

    let detailHtml = '';
    if (tool === 'bash') {
      detailHtml = `
        <div class="ds-claude-terminal-cmd">
          <span class="ds-claude-prompt">$</span>
          <span class="ds-claude-cmd-text">${escapeHtml(params.command || '')}</span>
        </div>
      `;
    } else if (tool === 'edit_file') {
      detailHtml = `
        <div class="ds-claude-file-meta">
          <span>File:</span> <code>${escapeHtml(params.file_path || '')}</code>
        </div>
        <div class="ds-claude-diff-preview">
          <div class="ds-claude-diff-chunk removed">- ${escapeHtml(params.old_string || '')}</div>
          <div class="ds-claude-diff-chunk added">+ ${escapeHtml(params.new_string || '')}</div>
        </div>
      `;
    } else if (tool === 'write_file') {
      const content = params.content || '';
      const contentPreview = content.substring(0, 400);
      detailHtml = `
        <div class="ds-claude-file-meta">
          <span>Write to:</span> <code>${escapeHtml(params.file_path || '')}</code>
        </div>
        <div class="ds-claude-code-preview">${escapeHtml(contentPreview)}${content.length > 400 ? '\n... (truncated preview)' : ''}</div>
      `;
    } else if (tool === 'read_file') {
      detailHtml = `
        <div class="ds-claude-file-meta">
          <span>File:</span> <code>${escapeHtml(params.file_path || '')}</code>
          ${params.offset !== undefined && params.offset !== null ? `<span class="ds-claude-badge-subtle">offset: ${escapeHtml(String(params.offset))}</span>` : ''}
          ${params.limit !== undefined && params.limit !== null ? `<span class="ds-claude-badge-subtle">limit: ${escapeHtml(String(params.limit))}</span>` : ''}
        </div>
      `;
    } else if (tool === 'list_dir') {
      detailHtml = `
        <div class="ds-claude-file-meta">
          <span>Directory:</span> <code>${escapeHtml(params.path || '.')}</code>
          ${params.recursive ? '<span class="ds-claude-badge-subtle">recursive</span>' : ''}
          ${params.max_entries !== undefined && params.max_entries !== null ? `<span class="ds-claude-badge-subtle">max_entries: ${escapeHtml(String(params.max_entries))}</span>` : ''}
        </div>
      `;
    } else {
      detailHtml = `<div class="ds-claude-code-preview">${escapeHtml(JSON.stringify(params, null, 2))}</div>`;
    }

    card.innerHTML = `
      <div class="ds-claude-tool-header">
        <div class="ds-claude-tool-left">
          <div class="ds-claude-tool-icon-wrap">${icon}</div>
          <span class="ds-claude-tool-action">${escapeHtml(action)}</span>
          <code class="ds-claude-tool-target" title="${escapeHtml(target)}">${escapeHtml(target)}</code>
        </div>
        <div class="ds-claude-tool-right">
          <span class="ds-claude-status-badge">
            <span class="ds-claude-status-dot"></span>
            <span>Completed</span>
          </span>
          <span class="ds-claude-chevron">▾</span>
        </div>
      </div>
      <div class="ds-claude-tool-body">
        ${detailHtml}
        <div class="ds-claude-tool-footer">
          <button type="button" class="ds-claude-view-raw-btn">Raw JSON</button>
        </div>
        <div class="ds-claude-tool-raw" style="display: none;">
          <pre><code>${escapeHtml(JSON.stringify(call, null, 2))}</code></pre>
        </div>
      </div>
    `;

    const header = card.querySelector('.ds-claude-tool-header');
    header.addEventListener('click', () => {
      card.classList.toggle('expanded');
    });

    const rawBtn = card.querySelector('.ds-claude-view-raw-btn');
    const rawBox = card.querySelector('.ds-claude-tool-raw');
    rawBtn.addEventListener('click', (e) => {
      e.stopPropagation();
      const isHidden = rawBox.style.display === 'none';
      rawBox.style.display = isHidden ? 'block' : 'none';
      rawBtn.textContent = isHidden ? 'Hide JSON' : 'Raw JSON';
    });

    return card;
  }

  // Transform User Tool Results (Raw user message -> Sleek Terminal Result Card)
  function transformUserToolResults() {
    const userNodes = document.querySelectorAll('.fbb737a4:not([data-claude-transformed]), .ds-message:not([data-claude-transformed])');

    userNodes.forEach(node => {
      // Must not be assistant message
      if (node.closest('.ds-markdown') || node.querySelector('.ds-markdown, .ds-assistant-message-main-content')) return;

      const text = node.innerText || '';
      if (!text.includes('"tool_result"')) return;

      const jsonObjs = extractJsonObjects(text);
      const toolResults = jsonObjs
        .map(obj => obj && obj.tool_result)
        .filter(res => res && typeof res === 'object');

      if (toolResults.length === 0) return;

      node.setAttribute('data-claude-transformed', 'true');
      node.classList.add('ds-claude-result-container');

      // Check for parent message wrapper as well
      const parentMsg = node.closest('.ds-message');
      if (parentMsg) {
        parentMsg.classList.add('ds-claude-result-container');
        parentMsg.setAttribute('data-claude-transformed', 'true');
      }

      // Hide the text children
      const collText = node.querySelector('.ds-collapsible-text') || (node.classList.contains('ds-collapsible-text') ? node : null);
      if (collText) {
        collText.classList.add('ds-claude-raw-source');
      } else {
        node.querySelectorAll('span, pre, code').forEach(el => {
          if (!el.closest('.ds-claude-result-card')) el.classList.add('ds-claude-raw-source');
        });
      }

      const toggleBtn = node.querySelector('.ds-collapsible-text-toggle-button');
      if (toggleBtn) toggleBtn.classList.add('ds-claude-raw-source');

      toolResults.forEach(res => {
        const card = createClaudeResultCard(res);
        node.appendChild(card);
      });
    });
  }

  function createClaudeResultCard(res) {
    const card = document.createElement('div');
    const isSuccess = Boolean(res.success);
    const tool = res.tool || 'tool';
    const output = res.output !== null && res.output !== undefined ? String(res.output) : '';
    const error = res.error !== null && res.error !== undefined ? String(res.error) : '';

    const lines = (output || error).split('\n');
    const lineCount = lines.length;

    let summary = '';
    if (!isSuccess) {
      summary = (error.split('\n')[0] || 'Execution failed').substring(0, 75);
    } else if (lineCount === 1 && lines[0].length < 75) {
      summary = lines[0];
    } else {
      summary = `${lineCount} line${lineCount !== 1 ? 's' : ''}`;
    }

    card.className = `ds-claude-result-card ${isSuccess ? 'success' : 'error'}`;
    const displayText = isSuccess ? (output || '(Command executed successfully with no output)') : (error || 'Error');

    card.innerHTML = `
      <div class="ds-claude-result-header">
        <div class="ds-claude-result-left">
          <span class="ds-claude-result-status-icon">${isSuccess ? '✓' : '✗'}</span>
          <span class="ds-claude-result-title">Result:</span>
          <span class="ds-claude-result-badge">${escapeHtml(tool)}</span>
          <span class="ds-claude-result-summary" title="${escapeHtml(summary)}">${escapeHtml(summary)}</span>
        </div>
        <div class="ds-claude-result-right">
          <span class="ds-claude-result-lines">${lineCount} lines</span>
          <span class="ds-claude-chevron">▾</span>
        </div>
      </div>
      <div class="ds-claude-result-body">
        <div class="ds-claude-terminal-box ${isSuccess ? '' : 'error-text'}">${escapeHtml(displayText)}</div>
      </div>
    `;

    // Collapsed by default if long (> 6 lines)
    if (lineCount > 6) {
      card.classList.add('collapsed');
    }

    const header = card.querySelector('.ds-claude-result-header');
    header.addEventListener('click', () => {
      card.classList.toggle('collapsed');
    });

    return card;
  }

  // Clean Sidebar Table of Contents / Outline
  function cleanSidebarOutline() {
    const tocItems = document.querySelectorAll('._72b6158:not([data-claude-cleaned]), ._189b4a0 ._81e7b5e div:not([data-claude-cleaned])');

    tocItems.forEach(item => {
      const text = item.textContent || '';
      if (!text.includes('"tool"') && !text.includes('```json')) return;

      if (text.includes('"tool_result"')) {
        const match = text.match(/"tool":\s*"([^"]+)"/);
        const toolName = match ? match[1] : 'tool';
        item.setAttribute('data-claude-cleaned', 'true');
        item.innerHTML = `<span class="ds-claude-toc-badge result">⚡ خروجی: <strong>${escapeHtml(toolName)}</strong></span>`;
      } else if (text.includes('"tool":')) {
        const match = text.match(/"tool":\s*"([^"]+)"/);
        const toolName = match ? match[1] : 'tool';
        item.setAttribute('data-claude-cleaned', 'true');
        item.innerHTML = `<span class="ds-claude-toc-badge call">⚡ ابزار: <strong>${escapeHtml(toolName)}</strong></span>`;
      }
    });
  }

  // Inject Claude Code Header Command Center Bar
  let lastHeaderBarSignature = '';
  function injectHeaderStatusBar() {
    const header = document.querySelector('.the-header, ._765a5cd');
    if (!header) return;

    let bar = document.getElementById('ds-claude-header-status-bar');
    const projectName = lastConfiguredProjectName || (lastConfiguredProjectPath ? lastConfiguredProjectPath.split(/[\\/]/).pop() : 'Harness');
    const modeInfo = MODE_METADATA[activePermissionMode] || { title: 'Bypass permissions' };
    const wtBranch = currentWorktreeState.enabled && currentWorktreeState.branch ? currentWorktreeState.branch : null;

    if (!bar) {
      bar = document.createElement('div');
      bar.id = 'ds-claude-header-status-bar';
      bar.className = 'ds-claude-header-bar';
      lastHeaderBarSignature = '';

      const insertPoint = header.querySelector('._9986c0c, ._9fcbeda') || header.firstElementChild;
      if (insertPoint && insertPoint.nextSibling) {
        header.insertBefore(bar, insertPoint.nextSibling);
      } else {
        header.appendChild(bar);
      }
    }

    const signature = `${projectName}|${modeInfo.title}|${wtBranch || ''}`;
    if (signature === lastHeaderBarSignature) return;
    lastHeaderBarSignature = signature;

    bar.innerHTML = `
      <span class="ds-claude-header-dot"></span>
      <span class="ds-claude-header-project">${escapeHtml(projectName)}</span>
      <span class="ds-claude-header-sep">/</span>
      <span class="ds-claude-header-mode">${escapeHtml(modeInfo.title)}</span>
      ${wtBranch ? `<span class="ds-claude-header-sep">🌿</span><span class="ds-claude-header-worktree">${escapeHtml(wtBranch)}</span>` : ''}
    `;
  }

  // --- Main DOM Observer & Auto-Send Trigger ---
  function handleDomUpdate() {
    syncSessionWithCurrentUrl();
    injectInputToolbarToggle();
    injectMessageButtons();
    transformAssistantToolCalls();
    transformUserToolResults();
    cleanSidebarOutline();
    injectHeaderStatusBar();

    const containers = getAllAssistantContainers();
    if (containers.length === 0) return;

    const latestContainer = containers[containers.length - 1];
    const data = extractAssistantMessage(latestContainer);
    if (!data || !data.message) return;

    const currentLength = data.message.length;
    latestExtractedMessage = data;

    const generating = isGeneratingActive();

    if (generating) {
      isCurrentlyStreaming = true;
      setWidgetState('busy');
      clearTimeout(textStabilityTimer);
      lastObservedLength = currentLength;
      return;
    }

    const isCompleted = isMessageFullyCompleted(latestContainer);

    if (currentLength !== lastObservedLength || isCurrentlyStreaming) {
      lastObservedLength = currentLength;
      clearTimeout(textStabilityTimer);

      textStabilityTimer = setTimeout(() => {
        const stillGenerating = isGeneratingActive();
        if (!stillGenerating && currentLength > 0) {
          isCurrentlyStreaming = false;
          setWidgetState('online');
          console.log('[DeepSeek Bridge] Message text stabilized and verified complete. Length:', currentLength);

          if (appSettings.autoSend) {
            const freshData = extractAssistantMessage(latestContainer);
            if (freshData) {
              dispatchMessageToServer(freshData, false);
            }
          }
        }
      }, 1500);
    } else if (isCompleted) {
      const hash = hashString(data.message.trim());
      if (appSettings.autoSend && !sentMessageHashes.has(hash)) {
        console.log('[DeepSeek Bridge] Full completion confirmed via Copy button. Sending...');
        clearTimeout(textStabilityTimer);
        isCurrentlyStreaming = false;
        setWidgetState('online');
        dispatchMessageToServer(data, false);
      }
    }
  }

  let domUpdatePending = false;
  const observer = new MutationObserver(() => {
    if (!domUpdatePending) {
      domUpdatePending = true;
      requestAnimationFrame(() => {
        domUpdatePending = false;
        handleDomUpdate();
      });
    }
  });

  observer.observe(document.documentElement, {
    childList: true,
    subtree: true,
    characterData: true
  });

  // --- Floating Status Widget ---
  function createFloatingWidget() {
    if (document.getElementById('ds-bridge-floating-widget')) return;

    const widget = document.createElement('div');
    widget.id = 'ds-bridge-floating-widget';
    widget.className = 'collapsed';

    widget.innerHTML = `
      <div class="ds-bridge-header" id="ds-bridge-header">
        <div class="ds-bridge-title">
          <span class="ds-bridge-dot" id="ds-bridge-dot"></span>
          <span>پل ارتباطی Localhost</span>
        </div>
        <button class="ds-bridge-toggle-btn" id="ds-bridge-collapse-btn">◀</button>
      </div>
      <div class="ds-bridge-body">
        <div class="ds-bridge-row">
          <span>آدرس مقصد:</span>
          <strong style="font-size:11px; color:#93c5fd;" id="ds-bridge-url-display">localhost:8000/chat/</strong>
        </div>
        <div class="ds-bridge-row">
          <span>ارسال خودکار:</span>
          <label style="cursor:pointer; display:flex; align-items:center; gap:4px;">
            <input type="checkbox" id="ds-bridge-auto-checkbox" ${appSettings.autoSend ? 'checked' : ''}>
            <span style="font-size:11.5px;">فعال</span>
          </label>
        </div>
        <button class="ds-bridge-btn" id="ds-bridge-send-last-btn">
          <span>🚀 ارسال آخرین پاسخ دیپ‌سیک</span>
        </button>
        <button class="ds-bridge-btn secondary" id="ds-bridge-test-btn">
          <span>🔄 بررسی اتصال سرور</span>
        </button>
      </div>
    `;

    document.body.appendChild(widget);

    const header = document.getElementById('ds-bridge-header');
    const collapseBtn = document.getElementById('ds-bridge-collapse-btn');
    const autoCheckbox = document.getElementById('ds-bridge-auto-checkbox');
    const sendLastBtn = document.getElementById('ds-bridge-send-last-btn');
    const testBtn = document.getElementById('ds-bridge-test-btn');

    header.addEventListener('click', () => {
      widget.classList.toggle('collapsed');
      collapseBtn.textContent = widget.classList.contains('collapsed') ? '◀' : '▼';
    });

    autoCheckbox.addEventListener('change', (e) => {
      if (e.target.checked) {
        handleTurnOnAutoSend();
      } else {
        setLocalAutoSend(false);
        showToast('ارسال خودکار پیام‌ها غیرفعال شد');
      }
    });

    sendLastBtn.addEventListener('click', (e) => {
      e.stopPropagation();
      const containers = getAllAssistantContainers();
      if (containers.length > 0) {
        const lastEl = containers[containers.length - 1];
        const data = extractAssistantMessage(lastEl);
        if (data && data.message) {
          dispatchMessageToServer(data, true);
          return;
        }
      }
      if (latestExtractedMessage) {
        dispatchMessageToServer(latestExtractedMessage, true);
      } else {
        showToast('هیچ پیامی در صفحه یافت نشد', 'error');
      }
    });

    testBtn.addEventListener('click', (e) => {
      e.stopPropagation();
      testBtn.disabled = true;
      testBtn.textContent = 'در حال بررسی...';
      chrome.runtime.sendMessage({ action: 'TEST_CONNECTION' }, (res) => {
        testBtn.disabled = false;
        testBtn.textContent = '🔄 بررسی اتصال سرور';
        if (res && res.connected) {
          setWidgetState('online');
          showToast(`سرور در دسترس است (${res.url}) - وضعیت ${res.status}`, 'success');
        } else {
          setWidgetState('offline');
          showToast(`خطا: سرور در دسترس نیست (${(res && res.error) || 'Timeout'})`, 'error');
        }
      });
    });

    updateWidgetStatus();
  }

  function setWidgetState(state) {
    const dot = document.getElementById('ds-bridge-dot');
    if (!dot) return;
    dot.className = 'ds-bridge-dot ' + (state === 'online' ? '' : state);
  }

  function updateWidgetStatus() {
    const urlDisplay = document.getElementById('ds-bridge-url-display');
    if (urlDisplay && appSettings.serverUrl) {
      try {
        const parsed = new URL(appSettings.serverUrl);
        urlDisplay.textContent = parsed.host + parsed.pathname;
      } catch (e) {
        urlDisplay.textContent = appSettings.serverUrl;
      }
    }
  }

  // Initialization
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', () => {
      createFloatingWidget();
      injectInputToolbarToggle();
      injectMessageButtons();
    });
  } else {
    createFloatingWidget();
    injectInputToolbarToggle();
    injectMessageButtons();
  }

  const checkInterval = setInterval(() => {
    injectInputToolbarToggle();
    injectMessageButtons();
  }, 1000);

  setTimeout(() => {
    chrome.runtime.sendMessage({ action: 'TEST_CONNECTION' }, (res) => {
      if (res && res.connected) {
        setWidgetState('online');
        console.log('[DeepSeek Bridge] Localhost server online at', res.url);
      } else {
        setWidgetState('offline');
        console.warn('[DeepSeek Bridge] Localhost server offline:', res && res.error);
      }
    });
  }, 1500);

})();
