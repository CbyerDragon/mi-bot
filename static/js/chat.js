const chatMessages = document.getElementById('chat-messages');
const messageInput = document.getElementById('message-input');
const sendBtn = document.getElementById('send-btn');
const newChatBtn = document.getElementById('new-chat-btn');
const infoForm = document.getElementById('info-form');
const chatContainer = document.getElementById('chat-container');
const userNameInput = document.getElementById('user-name');
const userStudentIdInput = document.getElementById('user-student-id');
const userSessionSelect = document.getElementById('user-session');
const submitInfoBtn = document.getElementById('submit-info-btn');
const nameError = document.getElementById('name-error');
const studentIdError = document.getElementById('student-id-error');

let conversationId = null;
let userInfo = { name: '', student_id: '', session: 1, previous_context: '' };

const SESSION_PROMPTS = {
    1: '您好，我是您的智能健康助手，您可以叫我"小助手"。在这一次对话里，我会专注于帮助您避免久坐、增加运动，逐步养成更健康的运动习惯。\n\n为了更完整地了解您的情况并给出更贴合的建议，请您持续和我对话，直到我主动结束本次对话为止。当对话结束时，我会在最后输出："对话结束"。\n\n那我们就从改善运动习惯这方面开始，请问有什么可以帮助您的？',
    2: (ctx) => `您好，我是您的智能健康助手，您可以叫我"小助手"。这是我们的第2次谈话。上次谈话的核心内容是：${ctx || '无'}。请您简单回顾一下上次的目标和执行情况，然后我们继续探讨。`,
    3: (ctx) => `您好，我是您的智能健康助手，您可以叫我"小助手"。这是我们的第3次谈话。上次谈话的核心内容是：${ctx || '无'}。请您简单回顾一下上次的目标和执行情况，然后我们继续探讨。`,
    4: (ctx) => `您好，我是您的智能健康助手，您可以叫我"小助手"。这是我们的第4次谈话。上次谈话的核心内容是：${ctx || '无'}。请您简单回顾一下上次的目标和执行情况，然后我们继续探讨。`
};

function initPage() {
    localStorage.removeItem('userInfo');
    chatContainer.style.display = 'none';
    userInfo = { name: '', student_id: '', session: 1, previous_context: '' };
    infoForm.classList.remove('hidden');
}

function validateUserInfo(name, student_id) {
    let isValid = true;
    const nameRegex = /^[\u4e00-\u9fa5a-zA-Z]+$/;
    const studentIdRegex = /^[0-9]+$/;

    if (!name || !nameRegex.test(name)) {
        nameError.textContent = '请输入有效的姓名';
        userNameInput.classList.add('error');
        isValid = false;
    } else {
        nameError.textContent = '';
        userNameInput.classList.remove('error');
    }

    if (!student_id || !studentIdRegex.test(student_id)) {
        studentIdError.textContent = '请输入学号';
        userStudentIdInput.classList.add('error');
        isValid = false;
    } else {
        studentIdError.textContent = '';
        userStudentIdInput.classList.remove('error');
    }

    return isValid;
}

function getWelcomeMessage(session, context) {
    const promptFn = SESSION_PROMPTS[session];
    return typeof promptFn === 'function' ? promptFn(context) : promptFn;
}

function addMessage(role, content) {
    const msgDiv = document.createElement('div');
    msgDiv.className = `message ${role}`;
    msgDiv.innerHTML = `<p>${content}</p>`;
    chatMessages.appendChild(msgDiv);
    chatMessages.scrollTop = chatMessages.scrollHeight;
}

function addWaitingAnimation() {
    const id = 'waiting-' + Date.now();
    const container = document.createElement('div');
    container.id = id;
    container.className = 'waiting-container';
    container.innerHTML = '<span class="waiting-name">智能健康助手</span><div class="waiting-animation"><div class="waiting-dot"></div><div class="waiting-dot"></div><div class="waiting-dot"></div></div>';
    chatMessages.appendChild(container);
    chatMessages.scrollTop = chatMessages.scrollHeight;
    return id;
}

function removeWaitingAnimation(id) {
    const el = document.getElementById(id);
    if (el) el.remove();
}

function addSystemMessage(content) {
    const msgDiv = document.createElement('div');
    msgDiv.className = 'message system';
    msgDiv.innerHTML = `<p>${content}</p>`;
    chatMessages.appendChild(msgDiv);
    addChatPrompt();
    chatMessages.scrollTop = chatMessages.scrollHeight;
}

function addChatPrompt() {
    if (document.querySelector('.chat-prompt')) return;
    const prompt = document.createElement('div');
    prompt.className = 'chat-prompt';
    prompt.innerHTML = `
        <h3>您可以这样说</h3>
        <div class="prompt-examples">
            <p>小助手，我办了健身房卡，但是却很难坚持去，你有什么办法吗？</p>
            <p>小助手，我最近腰有点不舒服，是不是和久坐有关？</p>
            <p>小助手，有什么不伤膝盖的运动？</p>
        </div>`;
    chatMessages.appendChild(prompt);
}

function showChatInterface(welcomeMsg) {
    infoForm.classList.add('hidden');
    chatContainer.style.display = 'flex';
    chatMessages.innerHTML = '';
    addSystemMessage(welcomeMsg);
}

async function loadPreviousContext(name, student_id, session) {
    try {
        const resp = await fetch('/api/load-context', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ name, student_id, session })
        });
        const data = await resp.json();
        return data.context || '';
    } catch (e) {
        console.error('Load context error:', e);
        return '';
    }
}

async function submitUserInfo() {
    const name = userNameInput.value.trim();
    const student_id = userStudentIdInput.value.trim();
    const session = parseInt(userSessionSelect.value);

    if (!validateUserInfo(name, student_id)) return;

    userInfo = { name, student_id, session, previous_context: '' };
    localStorage.setItem('userInfo', JSON.stringify(userInfo));

    if (session > 1) {
        userInfo.previous_context = await loadPreviousContext(name, student_id, session);
    }

    const welcomeMsg = getWelcomeMessage(session, userInfo.previous_context);
    showChatInterface(welcomeMsg);
}

function sendMessage() {
    const message = messageInput.value.trim();
    if (!message) return;

    addMessage('user', message);
    messageInput.value = '';
    sendBtn.disabled = true;

    const waitingId = addWaitingAnimation();
    const assistantMessageId = 'assistant-' + Date.now();

    const assistantMsgDiv = document.createElement('div');
    assistantMsgDiv.id = assistantMessageId;
    assistantMsgDiv.className = 'message assistant';
    assistantMsgDiv.innerHTML = '<p></p>';
    chatMessages.appendChild(assistantMsgDiv);
    chatMessages.scrollTop = chatMessages.scrollHeight;

    fetch('/api/chat/stream', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ message, conversation_id: conversationId, user_info: userInfo })
    })
    .then(response => {
        if (!response.ok) {
            throw new Error('Network response was not ok');
        }

        const reader = response.body.getReader();
        const decoder = new TextDecoder();
        let fullMessage = '';
        let receivedConversationId = null;
        let buffer = '';

        function processChunk(chunk) {
            if (chunk.done) {
                removeWaitingAnimation(waitingId);
                conversationId = receivedConversationId;
                sendBtn.disabled = false;
                return;
            }

            buffer += decoder.decode(chunk.value, { stream: true });

            const lines = buffer.split('\n');
            for (let i = 0; i < lines.length; i++) {
                const line = lines[i];
                if (line.startsWith('event: ')) {
                    const eventType = line.substring(6);
                    if (i + 1 < lines.length && lines[i + 1].startsWith('data: ')) {
                        const eventData = lines[i + 1].substring(6);

                        if (eventType === 'conversation_id') {
                            receivedConversationId = eventData;
                        } else if (eventType === 'message') {
                            fullMessage += eventData;
                            const assistantMsgElement = document.getElementById(assistantMessageId);
                            if (assistantMsgElement) {
                                assistantMsgElement.querySelector('p').textContent = fullMessage;
                                chatMessages.scrollTop = chatMessages.scrollHeight;
                            }
                        } else if (eventType === 'done') {
                            removeWaitingAnimation(waitingId);
                            conversationId = receivedConversationId;
                            sendBtn.disabled = false;
                        }
                    }
                }
            }

            if (lines.length > 0 && !lines[lines.length - 1].startsWith('event: ')) {
                buffer = lines[lines.length - 1];
            } else {
                buffer = '';
            }

            return reader.read().then(processChunk);
        }

        return reader.read().then(processChunk);
    })
    .catch(e => {
        removeWaitingAnimation(waitingId);
        console.error('Error:', e);
        addSystemMessage('抱歉，系统出错了，请稍后再试。');
        sendBtn.disabled = false;
    });
}

function startNewChat() {
    conversationId = null;
    const saved = localStorage.getItem('userInfo');

    if (saved) {
        userInfo = JSON.parse(saved);
        const welcomeMsg = getWelcomeMessage(userInfo.session, userInfo.previous_context);
        showChatInterface(welcomeMsg);
    } else {
        infoForm.classList.remove('hidden');
        chatContainer.style.display = 'none';
    }
}

function handleBeforeUnload() {
    if (conversationId && userInfo.name && userInfo.student_id) {
        navigator.sendBeacon('/api/save-conversation', JSON.stringify({
            conversation_id: conversationId,
            user_info: userInfo
        }));
    }
}

messageInput.addEventListener('keypress', e => e.key === 'Enter' && sendMessage());
sendBtn.addEventListener('click', sendMessage);
newChatBtn.addEventListener('click', startNewChat);
submitInfoBtn.addEventListener('click', submitUserInfo);
window.addEventListener('beforeunload', handleBeforeUnload);
window.onload = initPage;