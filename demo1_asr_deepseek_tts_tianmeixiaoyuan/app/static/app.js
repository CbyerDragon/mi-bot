let audioContext;
let processor;
let input;
let stream;
let recording = false;
let pcmChunks = [];

const recordBtn = document.getElementById("recordBtn");
const stopBtn = document.getElementById("stopBtn");
const statusEl = document.getElementById("status");
const chatEl = document.getElementById("chat");
const textInput = document.getElementById("textInput");
const sendTextBtn = document.getElementById("sendTextBtn");

function setStatus(text) { statusEl.textContent = text; }

function addMsg(role, text, meta = "") {
  const div = document.createElement("div");
  div.className = `msg ${role}`;
  const title = role === "user" ? "你" : role === "assistant" ? "助手" : "错误";
  div.innerHTML = `<strong>${title}：</strong><br>${escapeHtml(text)}${meta ? `<div class="meta">${escapeHtml(meta)}</div>` : ""}`;
  chatEl.prepend(div);
}

function escapeHtml(str) {
  return String(str).replace(/[&<>'"]/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;","'":"&#39;","\"":"&quot;"}[c]));
}

function downsampleBuffer(buffer, inputRate, outputRate) {
  if (outputRate === inputRate) return buffer;
  const ratio = inputRate / outputRate;
  const newLength = Math.round(buffer.length / ratio);
  const result = new Float32Array(newLength);
  let offsetResult = 0;
  let offsetBuffer = 0;
  while (offsetResult < result.length) {
    const nextOffsetBuffer = Math.round((offsetResult + 1) * ratio);
    let accum = 0;
    let count = 0;
    for (let i = offsetBuffer; i < nextOffsetBuffer && i < buffer.length; i++) {
      accum += buffer[i];
      count++;
    }
    result[offsetResult] = accum / Math.max(1, count);
    offsetResult++;
    offsetBuffer = nextOffsetBuffer;
  }
  return result;
}

function floatTo16BitPCM(float32) {
  const output = new Int16Array(float32.length);
  for (let i = 0; i < float32.length; i++) {
    const s = Math.max(-1, Math.min(1, float32[i]));
    output[i] = s < 0 ? s * 0x8000 : s * 0x7fff;
  }
  return output;
}

function mergeInt16(chunks) {
  const length = chunks.reduce((sum, c) => sum + c.length, 0);
  const result = new Int16Array(length);
  let offset = 0;
  for (const chunk of chunks) {
    result.set(chunk, offset);
    offset += chunk.length;
  }
  return result;
}

function encodeWav(samples, sampleRate) {
  const buffer = new ArrayBuffer(44 + samples.length * 2);
  const view = new DataView(buffer);
  function writeString(offset, str) {
    for (let i = 0; i < str.length; i++) view.setUint8(offset + i, str.charCodeAt(i));
  }
  writeString(0, "RIFF");
  view.setUint32(4, 36 + samples.length * 2, true);
  writeString(8, "WAVE");
  writeString(12, "fmt ");
  view.setUint32(16, 16, true);
  view.setUint16(20, 1, true);
  view.setUint16(22, 1, true);
  view.setUint32(24, sampleRate, true);
  view.setUint32(28, sampleRate * 2, true);
  view.setUint16(32, 2, true);
  view.setUint16(34, 16, true);
  writeString(36, "data");
  view.setUint32(40, samples.length * 2, true);
  let offset = 44;
  for (let i = 0; i < samples.length; i++, offset += 2) view.setInt16(offset, samples[i], true);
  return new Blob([view], { type: "audio/wav" });
}

async function startRecording() {
  stream = await navigator.mediaDevices.getUserMedia({ audio: true });
  audioContext = new (window.AudioContext || window.webkitAudioContext)();
  input = audioContext.createMediaStreamSource(stream);
  processor = audioContext.createScriptProcessor(4096, 1, 1);
  pcmChunks = [];
  recording = true;
  processor.onaudioprocess = e => {
    if (!recording) return;
    const channelData = e.inputBuffer.getChannelData(0);
    const downsampled = downsampleBuffer(channelData, audioContext.sampleRate, 16000);
    pcmChunks.push(floatTo16BitPCM(downsampled));
  };
  input.connect(processor);
  processor.connect(audioContext.destination);
  recordBtn.disabled = true;
  stopBtn.disabled = false;
  setStatus("录音中……");
}

async function stopRecordingAndSend() {
  recording = false;
  stopBtn.disabled = true;
  recordBtn.disabled = false;
  if (processor) processor.disconnect();
  if (input) input.disconnect();
  if (stream) stream.getTracks().forEach(t => t.stop());
  if (audioContext) await audioContext.close();
  const samples = mergeInt16(pcmChunks);
  const wavBlob = encodeWav(samples, 16000);
  await sendVoice(wavBlob);
}

async function sendVoice(wavBlob) {
  setStatus("上传音频并等待回复……");
  const formData = new FormData();
  formData.append("audio", wavBlob, "record.wav");
  try {
    const resp = await fetch("/api/voice-chat", { method: "POST", body: formData });
    const data = await resp.json();
    if (!resp.ok) throw new Error(data.detail || resp.statusText);
    renderResponse(data);
  } catch (err) {
    addMsg("err", err.message || String(err));
    setStatus("出错");
  }
}

async function sendText() {
  const text = textInput.value.trim();
  if (!text) return;
  setStatus("等待 DeepSeek 和 TTS……");
  try {
    const resp = await fetch("/api/text-chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text })
    });
    const data = await resp.json();
    if (!resp.ok) throw new Error(data.detail || resp.statusText);
    renderResponse(data);
  } catch (err) {
    addMsg("err", err.message || String(err));
    setStatus("出错");
  }
}

function renderResponse(data) {
  addMsg("user", data.user_text || "");
  addMsg("assistant", data.reply || "", `TTS 状态：${data.tts_status || ""}`);
  if (data.audio_base64) {
    const mime = data.audio_mime || "audio/mpeg";
    const audio = new Audio(`data:${mime};base64,${data.audio_base64}`);
    audio.play();
  } else if ("speechSynthesis" in window && data.reply) {
    const u = new SpeechSynthesisUtterance(data.reply);
    u.lang = "zh-CN";
    window.speechSynthesis.speak(u);
  }
  setStatus("完成");
}

recordBtn.addEventListener("click", startRecording);
stopBtn.addEventListener("click", stopRecordingAndSend);
sendTextBtn.addEventListener("click", sendText);
