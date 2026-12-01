"use strict";

(() => {
  const $ = (id) => document.getElementById(id);
  const storage = {
    get(key) { try { return sessionStorage.getItem(key) || ""; } catch { return ""; } },
    set(key, value) { try { value ? sessionStorage.setItem(key, value) : sessionStorage.removeItem(key); } catch { /* The active tab can still use its in-memory token. */ } },
  };
  const tokenKey = "nearby-voice.token";
  const queryKey = "nearby-voice.query";
  const recordLimitMs = 30000;
  let token = storage.get(tokenKey);
  let phase = "idle";
  let recording = null;
  let audioObjectUrl = "";
  let latestAudioUrl = "";
  let currentQueryId = storage.get(queryKey);
  let polling = false;
  let healthRequest = null;
  let isLeaving = false;
  let interactionEpoch = 0;

  const states = {
    preparing: ["준비하고 있어요", "현재 위치와 마이크를 확인하고 있어요."],
    recording: ["말을 마치면 눌러주세요", "최대 30초 동안 녹음할 수 있어요."],
    uploading: ["목소리를 보내고 있어요", "조금만 기다려주세요."],
    queued: ["곧 시작할게요", "앞선 요청이 끝나면 이어서 처리해요."],
    transcribing: ["말씀을 듣고 있어요", "음성에서 요청을 확인하고 있어요."],
    searching: ["이 동네를 살펴보고 있어요", "현재 지역의 식당을 웹에서 찾고 있어요."],
    speaking: ["답변을 준비하고 있어요", "찾은 식당을 익숙한 목소리로 읽고 있어요."],
    loading_audio: ["목소리를 가져오고 있어요", "아래에 찾은 식당을 먼저 확인해보세요."],
    idle: ["눌러서 말하기", "“근처 식당 다섯 개 찾아줘”"],
  };

  function setPhase(next, message) {
    phase = next;
    const [label, description] = states[next] || states.queued;
    $("action-label").textContent = label;
    $("status-message").textContent = message || description;
    const busy = next !== "idle" && next !== "recording";
    $("record-button").disabled = busy;
    $("record-button").setAttribute("aria-label", next === "recording" ? "녹음을 마치고 보내기" : busy ? label : "말하기 시작");
    $("voice-control").dataset.state = next;
    $("mic-icon").toggleAttribute("hidden", next !== "idle");
    $("send-icon").toggleAttribute("hidden", next !== "recording");
    $("busy-spinner").hidden = !busy;
    $("record-timer").hidden = next !== "recording";
    $("cancel-recording").hidden = next !== "recording";
    $("text-submit").disabled = next !== "idle";
    $("query-text").disabled = next !== "idle";
  }

  function showError(message, retryQuery = false) {
    $("error-message").textContent = message;
    $("error-banner").hidden = false;
    $("retry-query").hidden = !retryQuery;
  }

  function clearError() {
    $("error-banner").hidden = true;
    $("retry-query").hidden = true;
    $("error-message").textContent = "";
  }

  function showSettings() {
    $("access-token").value = token;
    if (!$("settings-dialog").open) $("settings-dialog").showModal();
  }

  function requireToken() {
    if (token) return;
    showSettings();
    throw new Error("먼저 연결 설정에 Windows 서버의 접속 토큰을 넣어주세요.");
  }

  function requireSecureContext() {
    if (!window.isSecureContext) {
      throw new Error("마이크와 위치를 쓰려면 HTTPS 주소로 열어야 해요. Windows 서버의 HTTPS 주소를 Safari에서 열어주세요.");
    }
  }

  function setConnection(state, label) {
    $("connection-status").dataset.state = state;
    $("connection-label").textContent = label;
  }

  async function request(path, options = {}, timeoutMs = 20000, responseType = "json") {
    const url = new URL(path, window.location.href);
    if (url.origin !== window.location.origin || !/^https?:$/.test(url.protocol) || !url.pathname.startsWith("/api/")) {
      throw new Error("서버가 잘못된 응답 주소를 보냈어요. 서버 설정을 확인해주세요.");
    }
    const controller = new AbortController();
    const timeout = window.setTimeout(() => controller.abort(), timeoutMs);
    try {
      const headers = new Headers(options.headers || {});
      headers.set("Authorization", `Bearer ${token}`);
      const response = await fetch(url, { ...options, headers, signal: controller.signal, credentials: "same-origin", cache: "no-store" });
      if (!response.ok) {
        let detail = "";
        try {
          const body = await response.json();
          detail = typeof body.detail === "string" ? body.detail : typeof body.error === "string" ? body.error : "";
        } catch { /* A proxy may send a non-JSON error page. */ }
        if (response.status === 401 || response.status === 403) throw new Error("접속 토큰을 확인해주세요. 연결 설정에서 올바른 토큰을 다시 넣을 수 있어요.");
        if (response.status === 413) throw new Error("녹음 파일이 너무 커요. 30초 이내로 다시 말해주세요.");
        if (response.status === 429) throw new Error("서버에 요청이 많아요. 잠시 후 다시 시도해주세요.");
        throw new Error(detail || `서버가 요청을 처리하지 못했어요. (HTTP ${response.status})`);
      }
      return responseType === "blob" ? await response.blob() : await response.json();
    } catch (error) {
      if (error.name === "AbortError") throw new Error("서버 응답이 늦어지고 있어요. Windows 서버가 켜져 있고 iPhone에서 연결할 수 있는지 확인해주세요.");
      if (error instanceof TypeError) throw new Error("서버에 연결하지 못했어요. iPhone의 네트워크와 Windows 서버 연결을 확인해주세요.");
      throw error;
    } finally {
      window.clearTimeout(timeout);
    }
  }

  async function checkHealth() {
    if (!token) {
      setConnection("unset", "연결 설정이 필요해요");
      return false;
    }
    if (healthRequest) return healthRequest;
    const checkedToken = token;
    setConnection("checking", "서버 연결 확인 중");
    healthRequest = (async () => {
      try {
        const health = await request("/api/health", {}, 12000);
        if (checkedToken !== token) return false;
        if (!health.ready) {
          const missing = Array.isArray(health.missing) ? health.missing.filter((item) => typeof item === "string").join(", ") : "";
          setConnection("error", "서버 설정을 확인해주세요");
          $("settings-status").textContent = `서버 준비가 필요해요.${missing ? ` 확인할 항목: ${missing}` : " Windows에서 서버 상태를 확인해주세요."}`;
          $("settings-status").dataset.error = "true";
          return false;
        }
        setConnection(health.busy ? "busy" : "ready", health.busy ? "서버가 다른 요청을 처리 중이에요" : "목소리로 안내할 준비가 됐어요");
        $("settings-status").textContent = "연결됐어요. 설정을 닫고 말해보세요.";
        $("settings-status").dataset.error = "false";
        return true;
      } catch (error) {
        if (checkedToken !== token) return false;
        setConnection("error", "서버에 연결할 수 없어요");
        $("settings-status").textContent = error.message;
        $("settings-status").dataset.error = "true";
        return false;
      } finally {
        healthRequest = null;
      }
    })();
    return healthRequest;
  }

  function currentLocation() {
    requireSecureContext();
    if (!navigator.geolocation) throw new Error("이 브라우저에서 현재 위치를 가져올 수 없어요. iPhone의 Safari에서 다시 열어주세요.");
    return new Promise((resolve, reject) => {
      navigator.geolocation.getCurrentPosition(
        (position) => {
          const { latitude, longitude, accuracy } = position.coords;
          if (!Number.isFinite(latitude) || !Number.isFinite(longitude) || Math.abs(latitude) > 90 || Math.abs(longitude) > 180) {
            reject(new Error("현재 위치를 확인할 수 없어요. iPhone의 위치 서비스를 확인하고 다시 시도해주세요."));
          } else if (!Number.isFinite(accuracy) || accuracy < 0 || accuracy > 1000) {
            reject(new Error("위치 오차가 커서 현재 동네를 확인하기 어려워요. iPhone의 정확한 위치를 켜고 다시 시도해주세요."));
          } else {
            resolve({ latitude, longitude, accuracy_m: accuracy });
          }
        },
        (error) => {
          if (error.code === 1) reject(new Error("위치 접근을 허용해주세요. iPhone의 설정에서 Safari의 위치 접근과 위치 서비스를 켠 뒤 다시 시도해주세요."));
          else if (error.code === 3) reject(new Error("현재 위치를 찾는 데 시간이 걸리고 있어요. 위치 서비스를 확인하고 다시 시도해주세요."));
          else reject(new Error("현재 위치를 찾지 못했어요. iPhone의 위치 서비스를 켜고 다시 시도해주세요."));
        },
        { enableHighAccuracy: true, timeout: 15000, maximumAge: 30000 },
      );
    });
  }

  function preferredMimeType() {
    const types = ["audio/mp4;codecs=mp4a.40.2", "audio/mp4", "audio/webm;codecs=opus", "audio/webm", "audio/ogg;codecs=opus"];
    return types.find((type) => MediaRecorder.isTypeSupported(type)) || "";
  }

  function releaseRecording(session) {
    clearInterval(session.timer);
    clearTimeout(session.limitTimer);
    session.stream.getTracks().forEach((track) => track.stop());
    if (recording === session) recording = null;
  }

  function cancelRecording() {
    const session = recording;
    if (!session) return;
    session.cancelled = true;
    if (session.recorder.state !== "inactive") session.recorder.stop();
    releaseRecording(session);
    if (!isLeaving) setPhase("idle", "녹음을 취소했어요. 다시 말할 수 있어요.");
  }

  function stopRecording() {
    if (recording?.recorder.state === "recording") {
      setPhase("uploading");
      recording.recorder.stop();
    }
  }

  async function startRecording() {
    if (phase !== "idle") return;
    const epoch = ++interactionEpoch;
    clearError();
    let stream;
    try {
      requireToken();
      requireSecureContext();
      if (!navigator.mediaDevices?.getUserMedia || !window.MediaRecorder) throw new Error("이 브라우저에서는 음성 녹음을 사용할 수 없어요. 최신 Safari에서 열거나 글로 요청해주세요.");
      setPhase("preparing", "주변 검색에 사용할 현재 위치를 확인하고 있어요.");
      const location = await currentLocation();
      if (isLeaving || document.hidden || epoch !== interactionEpoch) return;
      $("status-message").textContent = "마이크 접근을 허용하고 잠시 기다려주세요.";
      stream = await navigator.mediaDevices.getUserMedia({ audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true } });
      if (isLeaving || document.hidden || epoch !== interactionEpoch) { stream.getTracks().forEach((track) => track.stop()); return; }
      const mimeType = preferredMimeType();
      const recorder = new MediaRecorder(stream, mimeType ? { mimeType } : undefined);
      const session = { recorder, stream, location, chunks: [], startedAt: performance.now(), cancelled: false, timer: 0, limitTimer: 0 };
      recording = session;
      recorder.addEventListener("dataavailable", (event) => { if (event.data.size > 0) session.chunks.push(event.data); });
      recorder.addEventListener("error", () => {
        session.cancelled = true;
        if (recorder.state !== "inactive") recorder.stop();
        releaseRecording(session);
        setPhase("idle");
        showError("녹음을 계속할 수 없어요. 마이크를 사용하는 다른 앱을 확인하고 다시 시도해주세요.");
      });
      recorder.addEventListener("stop", async () => {
        releaseRecording(session);
        if (session.cancelled || isLeaving) return;
        const type = recorder.mimeType || session.chunks[0]?.type || "audio/mp4";
        const blob = new Blob(session.chunks, { type });
        if (!blob.size || performance.now() - session.startedAt < 300) {
          setPhase("idle");
          showError("녹음이 너무 짧아요. 버튼을 누른 뒤 요청을 말하고 다시 눌러주세요.");
          return;
        }
        const extension = type.includes("mp4") ? "m4a" : type.includes("ogg") ? "ogg" : "webm";
        const form = new FormData();
        form.append("audio", blob, `voice-query.${extension}`);
        for (const [key, value] of Object.entries(session.location)) form.append(key, String(value));
        await submitQuery("/api/queries", { method: "POST", body: form });
      });
      recorder.start(250);
      $("record-timer").textContent = "0:00 / 0:30";
      setPhase("recording");
      session.timer = window.setInterval(() => {
        const seconds = Math.min(30, Math.floor((performance.now() - session.startedAt) / 1000));
        $("record-timer").textContent = `0:${String(seconds).padStart(2, "0")} / 0:30`;
      }, 200);
      session.limitTimer = window.setTimeout(stopRecording, recordLimitMs);
    } catch (error) {
      if (epoch !== interactionEpoch) {
        stream?.getTracks().forEach((track) => track.stop());
        return;
      }
      if (recording) { recording.cancelled = true; releaseRecording(recording); }
      else if (stream) stream.getTracks().forEach((track) => track.stop());
      setPhase("idle");
      const denied = error.name === "NotAllowedError" || error.name === "PermissionDeniedError";
      const missing = error.name === "NotFoundError" || error.name === "DevicesNotFoundError";
      showError(denied ? "마이크 접근을 허용해주세요. Safari의 웹사이트 설정에서 마이크를 허용한 뒤 다시 눌러주세요." : missing ? "사용할 수 있는 마이크를 찾지 못했어요. iPhone의 Safari에서 다시 열거나 글로 요청해주세요." : error.message);
    }
  }

  function clearResults() {
    $("result-section").hidden = true;
    $("restaurant-list").replaceChildren();
    $("transcript-block").hidden = true;
    $("answer-text").textContent = "";
    $("audio-area").hidden = true;
    $("audio-status").hidden = true;
    $("retry-audio").hidden = true;
    latestAudioUrl = "";
    $("answer-audio").pause();
    $("answer-audio").removeAttribute("src");
    $("answer-audio").load();
    if (audioObjectUrl) URL.revokeObjectURL(audioObjectUrl);
    audioObjectUrl = "";
  }

  async function submitQuery(path, options) {
    setPhase("uploading");
    try {
      const query = await request(path, options, 45000);
      if (typeof query.id !== "string" || !query.id || query.id.length > 128) throw new Error("서버의 요청 번호를 확인할 수 없어요. 서버 상태를 확인해주세요.");
      clearResults();
      currentQueryId = query.id;
      storage.set(queryKey, currentQueryId);
      await pollQuery();
    } catch (error) {
      setPhase("idle");
      showError(error.message);
    }
  }

  const delay = (ms) => new Promise((resolve) => window.setTimeout(resolve, ms));

  async function pollQuery() {
    if (polling || !currentQueryId) return;
    polling = true;
    clearError();
    setPhase("queued");
    const expectedId = currentQueryId;
    const deadline = Date.now() + 15 * 60 * 1000;
    let failedAttempts = 0;
    try {
      while (!isLeaving && currentQueryId === expectedId && Date.now() < deadline) {
        let query;
        try {
          query = await request(`/api/queries/${encodeURIComponent(expectedId)}`, {}, 20000);
          failedAttempts = 0;
        } catch (error) {
          failedAttempts += 1;
          if (failedAttempts >= 3) throw error;
          $("status-message").textContent = "서버 연결을 다시 확인하고 있어요. 요청을 다시 보낼 필요는 없어요.";
          await delay(failedAttempts * 1500);
          continue;
        }
        if (query.status === "failed") {
          storage.set(queryKey, "");
          currentQueryId = "";
          const detail = typeof query.error === "string" ? query.error : query.error?.message;
          throw new Error(detail || "요청을 처리하지 못했어요. 다시 말하거나 서버 상태를 확인해주세요.");
        }
        if (typeof query.transcript === "string" && query.transcript) {
          $("transcript-text").textContent = query.transcript;
          $("transcript-block").hidden = false;
        }
        if (query.status === "completed") {
          renderResult(query);
          storage.set(queryKey, "");
          currentQueryId = "";
          if (typeof query.audio_url === "string" && query.audio_url) {
            latestAudioUrl = query.audio_url;
            setPhase("loading_audio");
            await loadAudio();
          } else {
            $("audio-status").textContent = "답변 음성을 받지 못했어요. 서버의 음성 합성 상태를 확인해주세요.";
            $("audio-status").hidden = false;
          }
          setPhase("idle", $("audio-area").hidden ? "검색 결과를 아래에서 확인해보세요." : "답변이 준비됐어요. 아래의 ‘답변 듣기’를 눌러보세요.");
          $("result-section").scrollIntoView({ behavior: window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "instant" : "smooth", block: "start" });
          return;
        }
        if (!["queued", "transcribing", "searching", "speaking"].includes(query.status)) throw new Error("서버가 알 수 없는 처리 상태를 보냈어요. 서버 상태를 확인해주세요.");
        setPhase(query.status);
        await delay(1200);
      }
      if (!isLeaving && currentQueryId) throw new Error("처리가 오래 걸리고 있어요. Windows 서버 상태를 확인한 뒤 ‘진행 상황 다시 확인’을 눌러주세요.");
    } catch (error) {
      if (!isLeaving) {
        setPhase("idle");
        showError(error.message, Boolean(currentQueryId));
      }
    } finally {
      polling = false;
    }
  }

  function sourceUrl(value) {
    if (typeof value !== "string" || !/^https?:\/\//i.test(value)) return "";
    try {
      const url = new URL(value);
      if (!["http:", "https:"].includes(url.protocol) || url.username || url.password) return "";
      const host = url.hostname.toLowerCase().replace(/\.$/, "");
      // Search results are public websites. IPv6 literals and local naming
      // schemes are not valid source links; normalized IPv4s are checked below.
      if (!host.includes(".") || host.includes("..") || host.includes(":") || /(?:^|\.)(?:localhost|local|internal|lan|home|test|invalid)$/.test(host) || host.endsWith(".home.arpa")) return "";
      if (/^\d+\.\d+\.\d+\.\d+$/.test(host)) {
        const [a, b, c] = host.split(".").map(Number);
        if (a === 0 || a === 10 || a === 127 || a >= 224 || (a === 100 && b >= 64 && b <= 127) || (a === 169 && b === 254) || (a === 172 && b >= 16 && b <= 31) || (a === 192 && (b === 0 || b === 168)) || (a === 198 && (b === 18 || b === 19 || (b === 51 && c === 100))) || (a === 203 && b === 0 && c === 113)) return "";
      }
      return url.href;
    } catch {
      return "";
    }
  }

  function renderResult(query) {
    $("answer-text").textContent = typeof query.answer === "string" ? query.answer : "";
    const restaurants = Array.isArray(query.restaurants) ? query.restaurants.slice(0, 5) : [];
    $("result-count").textContent = restaurants.length ? `${restaurants.length}곳` : "";
    $("result-heading").textContent = restaurants.length ? "여기 어때요?" : "검색 결과";
    const rows = restaurants.map((restaurant) => {
      const row = document.createElement("li");
      const top = document.createElement("div");
      top.className = "restaurant-top";
      const name = document.createElement("h3");
      name.className = "restaurant-name";
      name.textContent = typeof restaurant.name === "string" ? restaurant.name : "이름 없는 식당";
      top.append(name);
      row.append(top);
      if (typeof restaurant.address === "string" && restaurant.address.trim()) {
        const address = document.createElement("p");
        address.className = "restaurant-address";
        address.textContent = restaurant.address;
        row.append(address);
      }
      const href = sourceUrl(restaurant.url);
      if (href) {
        const link = document.createElement("a");
        link.className = "source-link";
        link.href = href;
        link.target = "_blank";
        link.rel = "noopener noreferrer";
        link.textContent = "출처 보기";
        link.setAttribute("aria-label", `${name.textContent} 출처 보기`);
        row.append(link);
      }
      return row;
    });
    $("restaurant-list").replaceChildren(...rows);
    $("result-section").hidden = false;
  }

  async function loadAudio() {
    if (!latestAudioUrl) return;
    $("audio-status").hidden = false;
    $("audio-status").textContent = "답변 음성을 가져오고 있어요.";
    $("retry-audio").hidden = true;
    try {
      const blob = await request(latestAudioUrl, {}, 45000, "blob");
      if (!blob.size) throw new Error("빈 음성 파일을 받았어요. 서버의 음성 합성 상태를 확인해주세요.");
      if (audioObjectUrl) URL.revokeObjectURL(audioObjectUrl);
      audioObjectUrl = URL.createObjectURL(blob);
      $("answer-audio").src = audioObjectUrl;
      $("answer-audio").load();
      $("audio-area").hidden = false;
      $("audio-status").hidden = true;
    } catch (error) {
      $("audio-status").textContent = `음성을 가져오지 못했어요. ${error.message}`;
      $("retry-audio").hidden = false;
    }
  }

  $("record-button").addEventListener("click", () => phase === "recording" ? stopRecording() : startRecording());
  $("cancel-recording").addEventListener("click", cancelRecording);
  $("settings-open").addEventListener("click", showSettings);
  $("settings-close").addEventListener("click", () => $("settings-dialog").close());
  $("connection-status").addEventListener("click", async () => { if (!token) showSettings(); else if (!await checkHealth()) showSettings(); });
  $("settings-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    token = $("access-token").value.trim();
    if (!token) return;
    storage.set(tokenKey, token);
    $("settings-status").textContent = "서버 연결을 확인하고 있어요.";
    $("settings-status").dataset.error = "false";
    if (healthRequest) await healthRequest;
    await checkHealth();
  });
  $("forget-token").addEventListener("click", () => {
    token = "";
    storage.set(tokenKey, "");
    $("access-token").value = "";
    $("settings-status").textContent = "이 탭에 보관한 토큰을 지웠어요.";
    $("settings-status").dataset.error = "false";
    setConnection("unset", "연결 설정이 필요해요");
  });
  $("text-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    if (phase !== "idle") return;
    const epoch = ++interactionEpoch;
    clearError();
    try {
      requireToken();
      const text = $("query-text").value.trim();
      if (!text) return;
      if (Array.from(text).length > 300) throw new Error("요청은 300자 이내로 적어주세요.");
      setPhase("preparing", "주변 검색에 사용할 현재 위치를 확인하고 있어요.");
      const location = await currentLocation();
      if (!isLeaving && !document.hidden && epoch === interactionEpoch) await submitQuery("/api/text-queries", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ text, ...location }) });
    } catch (error) {
      if (epoch !== interactionEpoch) return;
      setPhase("idle");
      showError(error.message);
    }
  });
  $("retry-query").addEventListener("click", () => { if (!token) showSettings(); else pollQuery(); });
  $("retry-audio").addEventListener("click", loadAudio);
  $("play-answer").addEventListener("click", async () => {
    try {
      const player = $("answer-audio");
      if (player.ended) player.currentTime = 0;
      await player.play();
      $("audio-status").hidden = true;
    } catch {
      $("audio-status").textContent = "아래 음성 재생기의 재생 버튼을 눌러주세요. 소리가 작으면 iPhone의 음량을 확인해주세요.";
      $("audio-status").hidden = false;
    }
  });
  $("answer-audio").addEventListener("error", () => {
    if (!$("answer-audio").getAttribute("src")) return;
    $("audio-status").textContent = "음성을 재생할 수 없어요. ‘음성 다시 받기’를 눌러 다시 받아주세요.";
    $("audio-status").hidden = false;
    $("retry-audio").hidden = false;
  });
  window.addEventListener("pagehide", () => {
    isLeaving = true;
    interactionEpoch += 1;
    if (phase === "preparing") setPhase("idle");
    cancelRecording();
    $("answer-audio").pause();
  });
  window.addEventListener("pageshow", (event) => {
    isLeaving = false;
    if (event.persisted && currentQueryId && token) pollQuery();
  });
  document.addEventListener("visibilitychange", () => {
    if (document.hidden && phase === "preparing") {
      interactionEpoch += 1;
      setPhase("idle");
      showError("화면을 벗어나 준비를 취소했어요. 이 화면을 열어둔 채 다시 시작해주세요.");
    }
    if (document.hidden && recording) {
      cancelRecording();
      showError("화면을 벗어나 녹음을 취소했어요. 이 화면을 열어둔 채 다시 말해주세요.");
    }
  });

  setPhase("idle");
  if (token) {
    checkHealth();
    if (currentQueryId) pollQuery();
  } else if (!window.isSecureContext) {
    showError("음성과 위치 검색을 쓰려면 Windows 서버의 HTTPS 주소로 열어주세요.");
  }
})();
