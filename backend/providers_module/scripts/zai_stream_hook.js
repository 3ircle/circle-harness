// Circle Harness - Z.ai Chat (`chat.z.ai`) Page-Level Live SSE Stream Interceptor
// Injected via Playwright context.add_init_script (and evaluated on restored tabs).
(function () {
  'use strict';

  if (window.__CIRCLE_ZAI_HOOK_INSTALLED__) return;
  window.__CIRCLE_ZAI_HOOK_INSTALLED__ = true;

  let reqCounter = 0;

  function emit(payload) {
    try {
      if (typeof window.__circleStreamEvent === 'function') {
        window.__circleStreamEvent(payload);
      }
    } catch (err) {
      // Ignore bridge callback errors if page is unloading
    }
  }

  function isCompletionRequest(url, method) {
    const u = (url || '').toLowerCase();
    const m = (method || 'GET').toUpperCase();
    if (
      u.includes('/api/v2/chat/completions') ||
      u.includes('/api/v1/chat/completions') ||
      u.includes('/api/chat/completions') ||
      u.includes('/api/paas/v4/chat/completions') ||
      u.includes('/chat/completions') ||
      u.includes('/chat/completion') ||
      u.includes('/chat/regenerate') ||
      u.includes('/chat/continue') ||
      (u.includes('z.ai') && u.includes('completion'))
    ) {
      return true;
    }
    return m === 'POST';
  }

  const originalFetch = window.fetch;

  window.fetch = async function (...args) {
    let reqUrl = '';
    let reqMethod = 'GET';
    try {
      if (typeof args[0] === 'string') {
        reqUrl = args[0];
      } else if (args[0] && typeof args[0].url === 'string') {
        reqUrl = args[0].url;
        if (args[0].method) reqMethod = args[0].method;
      }
      if (args[1] && args[1].method) {
        reqMethod = args[1].method;
      }
    } catch (_) {}

    const response = await originalFetch.apply(this, args);

    try {
      const effectiveUrl = (response && response.url) || reqUrl || '';
      const contentType = (response && response.headers && response.headers.get('content-type')) || '';
      const isEventStream = contentType.toLowerCase().includes('text/event-stream');

      if (
        isEventStream &&
        isCompletionRequest(effectiveUrl, reqMethod) &&
        response &&
        response.ok &&
        response.body &&
        !response.bodyUsed
      ) {
        const requestId = ++reqCounter;
        const [pageStream, bridgeStream] = response.body.tee();

        emit({
          type: 'stream_start',
          requestId: requestId,
          url: effectiveUrl,
          pageUrl: window.location.href
        });

        readStream(bridgeStream, requestId, effectiveUrl);

        return new Response(pageStream, {
          status: response.status,
          statusText: response.statusText,
          headers: response.headers
        });
      }
    } catch (err) {
      emit({
        type: 'stream_error',
        error: String(err && err.message ? err.message : err)
      });
    }

    return response;
  };

  async function readStream(stream, requestId, url) {
    const reader = stream.getReader();
    const decoder = new TextDecoder('utf-8');
    let buffer = '';
    let currentEvent = '';

    try {
      while (true) {
        const { done, value } = await reader.read();
        if (done) break;

        buffer += decoder.decode(value, { stream: true });
        const lines = buffer.split(/\r?\n/);
        buffer = lines.pop() || '';

        for (const line of lines) {
          const trimmed = line.trim();
          if (!trimmed) {
            currentEvent = '';
            continue;
          }
          if (trimmed.startsWith(':')) continue;

          if (trimmed.startsWith('event:')) {
            currentEvent = trimmed.slice(6).trim();
            continue;
          }

          if (trimmed.startsWith('data:')) {
            const dataStr = trimmed.slice(5).trim();
            emit({
              type: 'sse_line',
              requestId: requestId,
              event: currentEvent,
              raw: dataStr,
              url: url,
              pageUrl: window.location.href
            });
          }
        }
      }

      const tail = buffer.trim();
      if (tail.startsWith('data:')) {
        emit({
          type: 'sse_line',
          requestId: requestId,
          event: currentEvent,
          raw: tail.slice(5).trim(),
          url: url,
          pageUrl: window.location.href
        });
      }

      emit({
        type: 'stream_end',
        requestId: requestId,
        url: url,
        pageUrl: window.location.href
      });
    } catch (streamErr) {
      emit({
        type: 'stream_error',
        requestId: requestId,
        error: String(streamErr && streamErr.message ? streamErr.message : streamErr)
      });
    }
  }
})();
