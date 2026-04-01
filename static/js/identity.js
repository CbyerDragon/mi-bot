document.addEventListener('DOMContentLoaded', function() {
    const form = document.getElementById('identity-form');
    const nameInput = document.getElementById('name');
    const numberInput = document.getElementById('number');
    const sessionSelect = document.getElementById('session');
    
    // 从URL参数中获取用户信息
    function getURLParams() {
        const params = new URLSearchParams(window.location.search);
        return {
            name: params.get('name'),
            number: params.get('number'),
            session: params.get('session')
        };
    }
    
    // 预填充表单
    function prefillForm() {
        const params = getURLParams();
        if (params.name) {
            nameInput.value = params.name;
        }
        if (params.number) {
            numberInput.value = params.number;
        }
        if (params.session) {
            sessionSelect.value = params.session;
        }
    }
    
    // 页面加载时预填充表单
    prefillForm();
    
    form.addEventListener('submit', function(e) {
        e.preventDefault();
        
        const name = document.getElementById('name').value.trim();
        const number = document.getElementById('number').value.trim();
        const session = document.getElementById('session').value;
        
        if (!name || !number || !session) {
            alert('请填写所有必填字段');
            return;
        }
        
        if (number.length !== 4 || !/^\d{4}$/.test(number)) {
            alert('请输入正确的生日格式，例如3月31日填写0331');
            return;
        }
        
        // 检查用户是否是第一次使用系统
        const storageKey = `conversationHistory_${name}_${number}`;
        const hasHistory = localStorage.getItem(storageKey);
        
        // 如果用户选择第二或第三次对话，但没有历史记录，提示用户从第一次对话开始
        if ((parseInt(session) === 2 || parseInt(session) === 3) && !hasHistory) {
            alert('我们刚认识，请从第一次对话开始');
            return;
        }
        
        // 存储用户信息到localStorage
        localStorage.setItem('userInfo', JSON.stringify({
            name: name,
            number: number,
            session: parseInt(session)
        }));
        
        // 如果是第一次对话，清除之前的信息收集数据
        if (parseInt(session) === 1) {
            localStorage.removeItem('userDetails');
        }
        
        // 根据会话次数跳转到相应页面
        if (parseInt(session) === 1) {
            window.location.href = '/information';
        } else {
            window.location.href = `/chat${session}`;
        }
    });
});