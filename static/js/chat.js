const chatMessages = document.getElementById('chat-messages');
const messageInput = document.getElementById('message-input');
const sendBtn = document.getElementById('send-btn');
const newChatBtn = document.getElementById('new-chat-btn');
const infoForm = document.getElementById('info-form');
const chatContainer = document.getElementById('chat-container');
const userNameInput = document.getElementById('user-name');
const userNumberInput = document.getElementById('user-number');
const userSessionSelect = document.getElementById('user-session');
const submitInfoBtn = document.getElementById('submit-info-btn');
const nameError = document.getElementById('name-error');
const numberError = document.getElementById('number-error');

let conversationId = null;
let userInfo = { name: '', number: '', session: 1, previous_context: '' };

const SESSION_PROMPTS = {
    1: '您好，我是您的智能健康助手，您可以叫我"小助手"。在这一次对话里，我会专注于帮助您避免久坐、增加运动，逐步养成更健康的运动习惯。\n\n为了更完整地了解您的情况并给出更贴合的建议，请您持续和我对话，直到我主动结束本次对话为止。当对话结束时，我会在最后输出："对话结束"。\n\n那我们就从改善运动习惯这方面开始，请问有什么可以帮助您的？',
    2: (ctx) => `您好，我是您的智能健康助手，您可以叫我"小助手"。这是我们的第2次谈话。上次谈话的核心内容是：${ctx || '无'}。请您简单回顾一下上次的目标和执行情况，然后我们继续探讨。`,
    3: (ctx) => `您好，我是您的智能健康助手，您可以叫我"小助手"。这是我们的第3次谈话。上次谈话的核心内容是：${ctx || '无'}。请您简单回顾一下上次的目标和执行情况，然后我们继续探讨。`,
    4: (ctx) => `您好，我是您的智能健康助手，您可以叫我"小助手"。这是我们的第4次谈话。上次谈话的核心内容是：${ctx || '无'}。请您简单回顾一下上次的目标和执行情况，然后我们继续探讨。`
};

function initPage() {
    localStorage.removeItem('userInfo');
    chatContainer.style.display = 'none';
    userInfo = { name: '', number: '', session: 1, previous_context: '' };
    infoForm.classList.remove('hidden');
}

function validateUserInfo(name, number) {
    let isValid = true;
    const nameRegex = /^[a-zA-Z]+$/;
    const numberRegex = /^[0-9]{4}$/;

    if (!name || !nameRegex.test(name)) {
        nameError.textContent = '请输入有效的姓名缩写（仅字母）';
        userNameInput.classList.add('error');
        isValid = false;
    } else {
        nameError.textContent = '';
        userNameInput.classList.remove('error');
    }

    if (!number || !numberRegex.test(number)) {
        numberError.textContent = '请输入手机号后四位数';
        userNumberInput.classList.add('error');
        isValid = false;
    } else {
        numberError.textContent = '';
        userNumberInput.classList.remove('error');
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

async function loadPreviousContext(name, number, session) {
    try {
        const resp = await fetch('/api/load-context', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ name, number, session })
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
    const number = userNumberInput.value.trim();
    const session = parseInt(userSessionSelect.value);

    if (!validateUserInfo(name, number)) return;

    userInfo = { name, number, session, previous_context: '' };
    localStorage.setItem('userInfo', JSON.stringify(userInfo));

    if (session > 1) {
        userInfo.previous_context = await loadPreviousContext(name, number, session);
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

    fetch('/api/chat', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ message, conversation_id: conversationId, user_info: userInfo })
    })
    .then(r => r.json())
    .then(data => {
        removeWaitingAnimation(waitingId);
        conversationId = data.conversation_id;
        addMessage('assistant', data.message);
        sendBtn.disabled = false;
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
    if (conversationId && userInfo.name && userInfo.number) {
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
