document.addEventListener('DOMContentLoaded', function() {
    const messageList = document.getElementById('message-list');
    const chatForm = document.getElementById('chat-form');
    const messageInput = document.getElementById('message-input');
    const sendBtn = document.getElementById('send-btn');
    const newConversationBtn = document.getElementById('new-conversation-btn');
    const modeToggleBtn = document.getElementById('mode-toggle-btn');
    const keyboardToggleBtn = document.getElementById('keyboard-toggle-btn');
    const voiceStatus = document.getElementById('voice-status');
    const muteBtn = document.getElementById('mute-btn');
    const inputWrapper = document.getElementById('input-wrapper');
    const holdToSpeakBox = document.getElementById('hold-to-speak-box');
    const cancelZone = document.getElementById('cancel-zone');
    const voiceInputArea = document.getElementById('voice-input-area');
    const recordingIndicator = document.getElementById('recording-indicator');
    
    let conversationId = null;
    let isTyping = false;
    let isGeneratingPlan = false;
    let messages = [];
    let isMuted = false;
    let isVoiceMode = false;
    
    let startY = 0;
    let isCancelling = false;
    const CANCEL_THRESHOLD = 50;
    
    const userInfo = JSON.parse(localStorage.getItem('userInfo') || '{}');
    const userDetails = JSON.parse(localStorage.getItem('userDetails') || '{}');
    
    let audioContext;
    let processor;
    let input;
    let stream;
    let isRecording = false;
    let pcmChunks = [];
    let currentAudio = null;
    
    if (!userInfo.name || !userInfo.birthday) {
        window.location.href = '/identity';
        return;
    }
    
    if (userInfo.session === 1) {
        if (!userDetails.height || !userDetails.weight || !userDetails.age) {
            window.location.href = '/information';
            return;
        }
    }
    
    function saveConversationState() {
        const storageKey = `conversationState_${userInfo.name}_${userInfo.birthday}_${userInfo.session}`;
        const state = {
            messages: messages,
            conversationId: conversationId
        };
        try {
            localStorage.setItem(storageKey, JSON.stringify(state));
        } catch (e) {
            console.warn('保存对话状态失败（可能超出浏览器存储限额）:', e);
        }
    }
    
    function loadConversationState() {
        const storageKey = `conversationState_${userInfo.name}_${userInfo.birthday}_${userInfo.session}`;
        const state = localStorage.getItem(storageKey);
        if (state) {
            try {
                const parsedState = JSON.parse(state);
                if (parsedState.messages && parsedState.messages.length > 0) {
                    messages = parsedState.messages || [];
                    conversationId = parsedState.conversationId;
                    
                    messageList.innerHTML = '';
                    messages.forEach(msg => {
                        const messageDiv = document.createElement('div');
                        messageDiv.className = `message ${msg.role === 'user' ? 'user-message' : 'bot-message'}`;
                        messageDiv.textContent = msg.content;
                        if (msg.role === 'bot' && msg.audioBase64) {
                            const playBtn = createPlayButton(msg.audioBase64, msg.audioMime);
                            messageDiv.appendChild(playBtn);
                        }
                        messageList.appendChild(messageDiv);
                    });
                    messageList.scrollTop = messageList.scrollHeight;
                    console.log('对话状态加载成功:', messages.length, '条消息');
                    return true;
                } else {
                    console.log('没有保存的消息');
                    return false;
                }
            } catch (error) {
                console.error('加载对话状态失败', error);
                return false;
            }
        }
        console.log('没有找到对话状态');
        return false;
    }
    
    async function loadPreviousContext() {
        if (loadConversationState()) {
            return;
        }
        loadDefaultGreeting();
    }
    
    function loadDefaultGreeting() {
        const greetings = [];
        if (userInfo.session === 1) {
            greetings.push('你好，我是你的智能运动助手，你可以叫我"小助手"。在这一次对话里，我会专注于帮助你避免久坐、增加运动，逐步养成更健康的运动习惯。为了更完整地了解你的情况并给出更贴合的建议，请你持续和我对话，直到我主动结束本次对话为止。当对话结束时，我会在最后输出："对话结束"。');
            greetings.push('那我们就从制定运动计划开始，你认为自己的日常运动达标吗？');
        } else if (userInfo.session === 2) {
            greetings.push('你好！很高兴再次见到你。\n让我们来谈谈你最近的身体活动情况。\n上次我们制定了一个运动计划，\n我想听听你执行得怎么样？');
        } else if (userInfo.session === 3) {
            greetings.push('你好！很高兴又见到你。\n上次我们讨论了你的运动计划执行情况和遇到的困难。\n今天我们继续来看看你的进展如何？');
        }
        greetings.forEach(function(text) {
            const div = addMessage('bot', text);
            if (div) div.appendChild(createLazyPlayButton(text));
        });
    }
    
    function forceDefaultGreeting() {
        messageList.innerHTML = '';
        messages = [];
        conversationId = null;
        
        const storageKey = `conversationState_${userInfo.name}_${userInfo.birthday}_${userInfo.session}`;
        localStorage.removeItem(storageKey);
        
        loadDefaultGreeting();
    }
    
    function addThinkingMessage() {
        const thinkingDiv = document.createElement('div');
        thinkingDiv.className = 'thinking-message';
        thinkingDiv.id = 'thinking-message';
        thinkingDiv.innerHTML = `
            <div class="thinking-container">
                <div class="thinking-spinner"></div>
                <div class="thinking-text">
                    思考中<span class="thinking-dots"><span>.</span><span>.</span><span>.</span></span>
                </div>
            </div>
        `;
        messageList.appendChild(thinkingDiv);
        messageList.scrollTop = messageList.scrollHeight;
    }
    
    function removeThinkingMessage() {
        const thinkingDiv = document.getElementById('thinking-message');
        if (thinkingDiv) {
            thinkingDiv.remove();
        }
    }
    
    function stopCurrentAudio() {
        if (currentAudio) {
            currentAudio.pause();
            currentAudio = null;
        }
        document.querySelectorAll('.play-btn.playing').forEach(btn => {
            btn.classList.remove('playing');
            btn.innerHTML = '🔊 播放语音';
        });
    }
    
    function createPlayButton(audioBase64, audioMime) {
        const playBtn = document.createElement('button');
        playBtn.className = 'play-btn';
        playBtn.innerHTML = '🔊 播放语音';
        
        playBtn.addEventListener('click', function() {
            if (playBtn.classList.contains('playing')) {
                stopCurrentAudio();
            } else {
                if (isMuted) {
                    alert('语音输出已关闭，请先开启语音输出');
                    return;
                }
                
                stopCurrentAudio();
                
                playBtn.classList.add('playing');
                playBtn.innerHTML = '⏸️ 暂停';
                
                const audio = new Audio(`data:${audioMime || 'audio/mpeg'};base64,${audioBase64}`);
                currentAudio = audio;
                
                audio.addEventListener('ended', function() {
                    playBtn.classList.remove('playing');
                    playBtn.innerHTML = '🔊 播放语音';
                    currentAudio = null;
                });
                
                audio.addEventListener('error', function() {
                    playBtn.classList.remove('playing');
                    playBtn.innerHTML = '🔊 播放语音';
                    currentAudio = null;
                    if ('speechSynthesis' in window) {
                        playBtn.innerHTML = '🔊 使用浏览器语音';
                    }
                });
                
                audio.play();
            }
        });
        
        return playBtn;
    }
    
    function playAudioNow(audioBase64, audioMime, playBtn) {
        try {
            stopCurrentAudio();
            const audio = new Audio(`data:${audioMime || 'audio/mpeg'};base64,${audioBase64}`);
            currentAudio = audio;
            if (playBtn) {
                playBtn.classList.add('playing');
                playBtn.innerHTML = '⏸️ 暂停';
            }
            audio.addEventListener('ended', function() {
                if (playBtn) {
                    playBtn.classList.remove('playing');
                    playBtn.innerHTML = '🔊 播放语音';
                }
                currentAudio = null;
            });
            audio.addEventListener('error', function() {
                if (playBtn) {
                    playBtn.classList.remove('playing');
                    playBtn.innerHTML = '🔊 播放语音';
                }
                currentAudio = null;
            });
            const p = audio.play();
            if (p && p.catch) {
                p.catch(function() {
                    if (playBtn) {
                        playBtn.classList.remove('playing');
                        playBtn.innerHTML = '🔊 播放语音';
                    }
                });
            }
        } catch (e) {
            console.warn('播放失败:', e);
        }
    }
    
    // 文字回复也合成语音：显示消息后异步请求 TTS，附加播放按钮并按需自动播放
    function attachVoicePlayback(messageDiv, text, autoplay) {
        if (!text) return;
        fetch('/api/text-to-speech', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ text: text })
        })
        .then(function(r) { return r.json(); })
        .then(function(data) {
            if (!data || !data.success || !data.audio_base64) return;
            if (!messageDiv.isConnected) return;
            const playBtn = createPlayButton(data.audio_base64, data.audio_mime);
            messageDiv.appendChild(playBtn);
            if (autoplay !== false && !isMuted) {
                playAudioNow(data.audio_base64, data.audio_mime, playBtn);
            }
        })
        .catch(function(err) { console.warn('语音合成失败:', err); });
    }
    
    // 懒加载播放按钮：点击时才请求 TTS（用于开场白等）
    function createLazyPlayButton(text) {
        const btn = document.createElement('button');
        btn.className = 'play-btn';
        btn.innerHTML = '🔊 播放语音';
        btn.addEventListener('click', function() {
            if (btn.classList.contains('playing')) {
                stopCurrentAudio();
                return;
            }
            if (isMuted) {
                alert('语音输出已关闭，请先开启语音输出');
                return;
            }
            btn.innerHTML = '⏳ 合成中...';
            fetch('/api/text-to-speech', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ text: text })
            })
            .then(function(r) { return r.json(); })
            .then(function(data) {
                btn.innerHTML = '🔊 播放语音';
                if (!data || !data.success || !data.audio_base64) {
                    alert('语音合成失败，请稍后重试');
                    return;
                }
                playAudioNow(data.audio_base64, data.audio_mime, btn);
            })
            .catch(function() {
                btn.innerHTML = '🔊 播放语音';
                alert('语音合成失败，请稍后重试');
            });
        });
        return btn;
    }
    
    function addMessage(role, content, audioBase64 = null, audioMime = null) {
        const messageDiv = document.createElement('div');
        messageDiv.className = `message ${role === 'user' ? 'user-message' : 'bot-message'}`;
        messageDiv.textContent = content;
        
        if (role === 'bot' && audioBase64) {
            const playBtn = createPlayButton(audioBase64, audioMime);
            messageDiv.appendChild(playBtn);
        }
        
        messageList.appendChild(messageDiv);
        messageList.scrollTop = messageList.scrollHeight;
        
        messages.push({ role, content, timestamp: Date.now(), audioBase64, audioMime });
        saveConversationState();
        
        return messageDiv;
    }
    
    function typeMessage(messageElement, text, speed = 30) {
        return new Promise((resolve) => {
            let index = 0;
            messageElement.textContent = '';
            
            function type() {
                if (index < text.length) {
                    messageElement.textContent += text.charAt(index);
                    index++;
                    messageList.scrollTop = messageList.scrollHeight;
                    setTimeout(type, speed);
                } else {
                    resolve();
                }
            }
            
            type();
        });
    }
    
    function setVoiceStatus(text, isActive = false) {
        voiceStatus.textContent = text;
        if (isActive) {
            voiceStatus.classList.add('active');
        } else {
            voiceStatus.classList.remove('active');
        }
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
    
    function showRecordingIndicator() {
        recordingIndicator.style.display = 'flex';
    }
    
    function hideRecordingIndicator() {
        recordingIndicator.style.display = 'none';
    }
    
    function updateCancelState(currentY) {
        const diff = startY - currentY;
        
        if (diff > CANCEL_THRESHOLD) {
            isCancelling = true;
            holdToSpeakBox.classList.remove('holding');
            holdToSpeakBox.classList.add('cancel');
            holdToSpeakBox.querySelector('span').textContent = '放弃此次录音';
            cancelZone.classList.add('active');
        } else {
            isCancelling = false;
            holdToSpeakBox.classList.remove('cancel');
            holdToSpeakBox.classList.add('holding');
            holdToSpeakBox.querySelector('span').textContent = '按住说话';
            cancelZone.classList.remove('active');
        }
    }
    
    function toggleMode() {
        isVoiceMode = !isVoiceMode;
        
        if (isVoiceMode) {
            modeToggleBtn.style.display = 'none';
            keyboardToggleBtn.style.display = 'flex';
            inputWrapper.style.display = 'none';
            voiceInputArea.style.display = 'block';
            sendBtn.style.display = 'none';
        } else {
            modeToggleBtn.style.display = 'flex';
            keyboardToggleBtn.style.display = 'none';
            inputWrapper.style.display = 'flex';
            voiceInputArea.style.display = 'none';
            sendBtn.style.display = 'block';
            messageInput.focus();
        }
    }
    
    async function startRecording(e) {
        try {
            const event = e.touches ? e.touches[0] : e;
            startY = event.clientY;
            isCancelling = false;
            
            if (!window.isSecureContext || !navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
                alert('当前环境无法使用麦克风：请用 https:// 打开本页面（手机端同样需要 HTTPS）。');
                setVoiceStatus('');
                return;
            }
            
            stopCurrentAudio();
            
            stream = await navigator.mediaDevices.getUserMedia({
                audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true }
            });
            audioContext = new (window.AudioContext || window.webkitAudioContext)();
            if (audioContext.state === 'suspended') {
                await audioContext.resume();
            }
            input = audioContext.createMediaStreamSource(stream);
            processor = audioContext.createScriptProcessor(4096, 1, 1);
            pcmChunks = [];
            isRecording = true;
            
            processor.onaudioprocess = e => {
                if (!isRecording) return;
                const channelData = e.inputBuffer.getChannelData(0);
                const downsampled = downsampleBuffer(channelData, audioContext.sampleRate, 16000);
                pcmChunks.push(floatTo16BitPCM(downsampled));
            };
            
            input.connect(processor);
            processor.connect(audioContext.destination);
            
            showRecordingIndicator();
            setVoiceStatus('正在录音...', true);
            holdToSpeakBox.classList.add('holding');
            holdToSpeakBox.classList.remove('cancel');
            cancelZone.classList.remove('active');
        } catch (error) {
            console.error('录音启动失败:', error);
            let tip = '无法访问麦克风，请确保已授权麦克风权限。';
            if (error && error.name === 'NotAllowedError') {
                tip = '麦克风权限被拒绝：请在浏览器地址栏允许本网站使用麦克风后重试。';
            } else if (error && error.name === 'NotFoundError') {
                tip = '未检测到麦克风设备，请检查设备后重试。';
            } else if (error && error.name === 'NotReadableError') {
                tip = '麦克风被其他程序占用，请关闭占用程序后重试。';
            }
            alert(tip);
            setVoiceStatus('');
        }
    }
    
    async function stopRecordingAndSend() {
        if (!isRecording) return;
        
        isRecording = false;
        holdToSpeakBox.classList.remove('holding');
        holdToSpeakBox.classList.remove('cancel');
        cancelZone.classList.remove('active');
        hideRecordingIndicator();
        
        if (processor) processor.disconnect();
        if (input) input.disconnect();
        if (stream) stream.getTracks().forEach(t => t.stop());
        if (audioContext) await audioContext.close();
        
        if (isCancelling) {
            setVoiceStatus('已取消录音');
            setTimeout(() => {
                setVoiceStatus('');
            }, 1500);
            isCancelling = false;
            return;
        }
        
        if (pcmChunks.length === 0) {
            setVoiceStatus('');
            return;
        }
        
        const samples = mergeInt16(pcmChunks);
        const wavBlob = encodeWav(samples, 16000);
        
        setVoiceStatus('正在识别语音...', true);
        await sendVoice(wavBlob);
    }
    
    async function sendVoice(wavBlob) {
        isTyping = true;
        
        try {
            const formData = new FormData();
            formData.append("audio", wavBlob, "record.wav");
            formData.append("conversation_id", conversationId || "");
            formData.append("session", userInfo.session || 1);
            formData.append("name", userInfo.name || "");
            formData.append("birthday", userInfo.birthday || "");
            formData.append("student_id", userInfo.student_id || "");
            formData.append("height", userDetails.height || "");
            formData.append("weight", userDetails.weight || "");
            formData.append("age", userDetails.age || "");
            
            const response = await fetch('/api/voice-chat', {
                method: 'POST',
                body: formData
            });
            
            const data = await response.json();
            
            if (!response.ok) {
                throw new Error(data.detail || response.statusText);
            }
            
            conversationId = data.conversation_id;
            
            setVoiceStatus('');
            
            addMessage('user', data.user_text || '');
            
            addThinkingMessage();
            
            const botMessage = document.createElement('div');
            botMessage.className = 'message bot-message';
            messageList.appendChild(botMessage);
            messageList.scrollTop = messageList.scrollHeight;
            
            await typeMessage(botMessage, data.reply || '', 20);
            
            const audioBase64 = data.audio_base64;
            const audioMime = data.audio_mime;
            
            if (audioBase64) {
                const playBtn = createPlayButton(audioBase64, audioMime);
                botMessage.appendChild(playBtn);
                
                if (!isMuted && !currentAudio) {
                    try {
                        const audio = new Audio(`data:${audioMime || 'audio/mpeg'};base64,${audioBase64}`);
                        currentAudio = audio;
                        
                        audio.addEventListener('ended', function() {
                            playBtn.classList.remove('playing');
                            playBtn.innerHTML = '🔊 播放语音';
                            currentAudio = null;
                        });
                        
                        audio.addEventListener('error', function() {
                            playBtn.classList.remove('playing');
                            playBtn.innerHTML = '🔊 播放语音';
                            currentAudio = null;
                        });
                        
                        playBtn.classList.add('playing');
                        playBtn.innerHTML = '⏸️ 暂停';
                        audio.play();
                    } catch (e) {
                        console.log('自动播放被阻止，用户可手动点击播放');
                    }
                }
            }
            
            messages.push({ 
                role: 'bot', 
                content: data.reply || '', 
                timestamp: Date.now(),
                audioBase64,
                audioMime
            });
            saveConversationState();
            
            if (data.reply && (data.reply.includes('对话结束') || data.reply.includes('今天的谈话就到这里'))) {
                handleConversationEnd(data.reply);
            }
            
        } catch (error) {
            console.error('语音聊天失败:', error);
            setVoiceStatus('');
            addMessage('bot', '抱歉，语音识别或回复生成失败，请尝试文字输入。');
        } finally {
            removeThinkingMessage();
            isTyping = false;
        }
    }
    
    function handleConversationEnd(messageContent) {
        addMessage('bot', '请稍等，正在依据对话历史生成你的运动计划，请耐心等待，不要离开页面。不久后可以前往"我的计划"界面查看计划');
        
        isGeneratingPlan = true;
        
        fetch('/api/generate-plan', {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json'
            },
            body: JSON.stringify({
                user_info: userInfo,
                conversation_id: conversationId
            })
        })
        .then(response => response.json())
        .then(planData => {
            if (planData.success) {
                localStorage.setItem('activityPlan', planData.plan);
                
                const storageKey = `conversationHistory_${userInfo.name}_${userInfo.birthday}`;
                let history = JSON.parse(localStorage.getItem(storageKey) || '[]');
                history.push({
                    id: conversationId,
                    timestamp: new Date().toISOString(),
                    created_at: new Date().toISOString(),
                    session: userInfo.session,
                    context: planData.plan.substring(0, 100) + '...'
                });
                localStorage.setItem(storageKey, JSON.stringify(history));
                
                isGeneratingPlan = false;
                setTimeout(() => {
                    window.location.href = '/plan';
                }, 2000);
            } else {
                let planText = messageContent;
                const endKeywords = ['对话结束', '今天的谈话就到这里', '下次见', '再见'];
                for (const keyword of endKeywords) {
                    if (planText.includes(keyword)) {
                        const index = planText.indexOf(keyword);
                        planText = planText.substring(0, index).trim();
                        break;
                    }
                }
                
                localStorage.setItem('activityPlan', planText);
                
                const storageKey = `conversationHistory_${userInfo.name}_${userInfo.birthday}`;
                let history = JSON.parse(localStorage.getItem(storageKey) || '[]');
                history.push({
                    id: conversationId,
                    timestamp: new Date().toISOString(),
                    created_at: new Date().toISOString(),
                    session: userInfo.session,
                    context: planText.substring(0, 100) + '...'
                });
                localStorage.setItem(storageKey, JSON.stringify(history));
                
                isGeneratingPlan = false;
                setTimeout(() => {
                    window.location.href = '/plan';
                }, 2000);
            }
        })
        .catch(error => {
            console.error('生成计划失败', error);
            let planText = messageContent;
            const endKeywords = ['对话结束', '今天的谈话就到这里', '下次见', '再见'];
            for (const keyword of endKeywords) {
                if (planText.includes(keyword)) {
                    const index = planText.indexOf(keyword);
                    planText = planText.substring(0, index).trim();
                    break;
                }
            }
            
            localStorage.setItem('activityPlan', planText);
            
            const storageKey = `conversationHistory_${userInfo.name}_${userInfo.student_id}`;
            let history = JSON.parse(localStorage.getItem(storageKey) || '[]');
            history.push({
                id: conversationId,
                timestamp: new Date().toISOString(),
                created_at: new Date().toISOString(),
                session: userInfo.session,
                context: planText.substring(0, 100) + '...'
            });
            localStorage.setItem(storageKey, JSON.stringify(history));
            
            isGeneratingPlan = false;
            setTimeout(() => {
                window.location.href = '/plan';
            }, 2000);
        });
    }
    
    chatForm.addEventListener('submit', async function(e) {
        e.preventDefault();
        if (isTyping) return;
        
        const message = messageInput.value.trim();
        if (!message) return;
        
        isTyping = true;
        sendBtn.disabled = true;
        messageInput.disabled = true;
        
        addMessage('user', message);
        messageInput.value = '';
        
        addThinkingMessage();
        
        const reqBody = JSON.stringify({
            message: message,
            conversation_id: conversationId,
            user_info: { ...userInfo, ...userDetails }
        });

        // 带超时控制的 fetch，超时或网络失败后自动重试 1 次
        async function fetchWithRetry(body, maxAttempts) {
            for (let attempt = 1; attempt <= maxAttempts; attempt++) {
                const controller = new AbortController();
                const timer = setTimeout(() => controller.abort(), 30000);
                try {
                    const resp = await fetch('/api/chat', {
                        method: 'POST',
                        headers: { 'Content-Type': 'application/json' },
                        body: body,
                        signal: controller.signal
                    });
                    clearTimeout(timer);
                    if (!resp.ok) {
                        throw new Error('服务器返回错误状态: ' + resp.status);
                    }
                    return await resp.json();
                } catch (err) {
                    clearTimeout(timer);
                    if (attempt < maxAttempts) {
                        console.warn('第' + attempt + '次请求失败，正在重试...', err.message);
                        await new Promise(r => setTimeout(r, 1500));
                        continue;
                    }
                    throw err;
                }
            }
        }

        try {
            const data = await fetchWithRetry(reqBody, 2);

            removeThinkingMessage();

            conversationId = data.conversation_id;
            const messageContent = data.message || data.response || '';

            if (!messageContent) {
                throw new Error('服务器返回了空内容');
            }

            const botMessage = document.createElement('div');
            botMessage.className = 'message bot-message';
            messageList.appendChild(botMessage);
            messageList.scrollTop = messageList.scrollHeight;

            await typeMessage(botMessage, messageContent, 20);

            // 文字回复也生成语音（语音输出）
            attachVoicePlayback(botMessage, messageContent, true);

            messages.push({ role: 'bot', content: messageContent, timestamp: Date.now() });
            saveConversationState();

            if (messageContent.includes('对话结束') || messageContent.includes('今天的谈话就到这里')) {
                handleConversationEnd(messageContent);
            }

        } catch (error) {
            console.error('发送消息失败', error);
            removeThinkingMessage();
            const isNetwork = error.name === 'AbortError' || error.message.includes('Failed to fetch');
            addMessage('bot', isNetwork
                ? '网络开小差了，请再说一遍'
                : '抱歉，处理您的消息时出现问题：' + error.message);
        } finally {
            isTyping = false;
            sendBtn.disabled = false;
            messageInput.disabled = false;
            messageInput.focus();
        }
    });
    
    messageInput.addEventListener('focus', function() {
        inputWrapper.classList.add('focused');
    });
    
    messageInput.addEventListener('blur', function() {
        inputWrapper.classList.remove('focused');
    });
    
    modeToggleBtn.addEventListener('click', function() {
        if (isTyping) {
            alert('正在生成回复，请稍等片刻');
            return;
        }
        toggleMode();
    });
    
    keyboardToggleBtn.addEventListener('click', function() {
        if (isTyping) {
            alert('正在生成回复，请稍等片刻');
            return;
        }
        toggleMode();
    });
    
    holdToSpeakBox.addEventListener('mousedown', function(e) {
        if (isTyping) {
            alert('正在生成回复，请稍等片刻');
            return;
        }
        startRecording(e);
    });
    
    holdToSpeakBox.addEventListener('touchstart', function(e) {
        if (isTyping) {
            alert('正在生成回复，请稍等片刻');
            return;
        }
        e.preventDefault();
        startRecording(e);
    });
    
    document.addEventListener('mousemove', function(e) {
        if (!isRecording) return;
        updateCancelState(e.clientY);
    });
    
    document.addEventListener('touchmove', function(e) {
        if (!isRecording) return;
        e.preventDefault();
        const touch = e.touches[0];
        updateCancelState(touch.clientY);
    });
    
    document.addEventListener('mouseup', function() {
        if (isRecording) {
            stopRecordingAndSend();
        }
    });
    
    document.addEventListener('touchend', function() {
        if (isRecording) {
            stopRecordingAndSend();
        }
    });
    
    holdToSpeakBox.addEventListener('mouseleave', function() {
        if (isRecording && !isCancelling) {
            stopRecordingAndSend();
        }
    });
    
    muteBtn.addEventListener('click', function() {
        isMuted = !isMuted;
        if (isMuted) {
            muteBtn.classList.add('muted');
            muteBtn.textContent = '🔇';
            muteBtn.title = '开启语音输出';
            if (currentAudio) {
                currentAudio.pause();
                currentAudio = null;
            }
        } else {
            muteBtn.classList.remove('muted');
            muteBtn.textContent = '🔊';
            muteBtn.title = '关闭语音输出';
        }
    });
    
    window.addEventListener('beforeunload', function(e) {
        saveConversationState();
        if (isTyping) {
            e.preventDefault();
            e.returnValue = '正在生成回复，请稍等片刻再离开页面';
            return '正在生成回复，请稍等片刻再离开页面';
        } else if (isGeneratingPlan) {
            e.preventDefault();
            e.returnValue = '正在生成运动计划，请稍等片刻再离开页面';
            return '正在生成运动计划，请稍等片刻再离开页面';
        } else if (isRecording) {
            e.preventDefault();
            e.returnValue = '正在录音，请稍等片刻再离开页面';
            return '正在录音，请稍等片刻再离开页面';
        }
    });
    
    loadPreviousContext();
    
    const navLinks = document.querySelectorAll('.navbar-menu a');
    navLinks.forEach(link => {
        link.addEventListener('click', function(e) {
            if (isTyping) {
                e.preventDefault();
                alert('正在生成回复，请稍等片刻再导航');
            } else if (isGeneratingPlan) {
                e.preventDefault();
                alert('正在生成运动计划，请稍等片刻，系统会自动跳转到计划页面');
            } else if (isRecording) {
                e.preventDefault();
                alert('正在录音，请先停止录音再导航');
            }
        });
    });
    
    newConversationBtn.addEventListener('click', function() {
        if (isTyping) {
            alert('正在生成回复，请稍等片刻再开始新对话');
            return;
        }
        if (isRecording) {
            alert('正在录音，请先停止录音');
            return;
        }
        
        if (confirm('确定要开始新对话吗？')) {
            localStorage.removeItem('conversationHistory');
            localStorage.removeItem('activityPlan');
            const storageKey = `conversationState_${userInfo.name}_${userInfo.birthday}_${userInfo.session}`;
            localStorage.removeItem(storageKey);
            
            messageList.innerHTML = '';
            messages = [];
            
            conversationId = null;
            
            loadPreviousContext();
            
            alert('已开始新对话');
        }
    });
});