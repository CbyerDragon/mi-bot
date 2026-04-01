document.addEventListener('DOMContentLoaded', function() {
    // 从localStorage获取计划信息
    const plan = localStorage.getItem('activityPlan');
    if (plan) {
        document.getElementById('plan-content').textContent = plan;
    } else {
        document.getElementById('plan-content').textContent = '未找到计划信息，请重新进行对话。';
    }
    
    // 检查浏览器是否支持语音识别
    if ('SpeechRecognition' in window || 'webkitSpeechRecognition' in window) {
        const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;
        const recognition = new SpeechRecognition();
        recognition.lang = 'zh-CN';
        recognition.continuous = false;
        recognition.interimResults = false;
        
        document.getElementById('start-verification').addEventListener('click', function() {
            recognition.start();
            document.getElementById('verification-result').textContent = '正在聆听...';
        });
        
        recognition.onresult = function(event) {
            const transcript = event.results[0][0].transcript;
            document.getElementById('verification-result').textContent = `您说: ${transcript}`;
            
            // 分析回答
            const lowerTranscript = transcript.toLowerCase();
            let confirmed = false;
            if (lowerTranscript.includes('可以') || lowerTranscript.includes('好的') || lowerTranscript.includes('行') || lowerTranscript.includes('同意')) {
                confirmed = true;
                localStorage.setItem('planConfirmed', 'true');
            } else {
                localStorage.setItem('planConfirmed', 'false');
            }
            
            // 保存确认结果到后端
            saveVerification(confirmed);
            
            // 显示完成按钮
            document.getElementById('next-step').style.display = 'block';
        };
        
        recognition.onerror = function(event) {
            document.getElementById('verification-result').textContent = '识别失败，请重试';
        };
    } else {
        alert('您的浏览器不支持语音识别功能，请使用Chrome浏览器');
    }
    
    // 保存确认结果
    async function saveVerification(confirmed) {
        const userInfo = JSON.parse(localStorage.getItem('userInfo') || '{}');
        const plan = localStorage.getItem('activityPlan') || '';
        
        try {
            const response = await fetch('/api/verification/save', {
                method: 'POST',
                headers: {
                    'Content-Type': 'application/json'
                },
                body: JSON.stringify({
                    userInfo: userInfo,
                    plan: plan,
                    confirmed: confirmed
                })
            });
            
            const data = await response.json();
            if (!data.success) {
                console.error('保存确认结果失败:', data.message);
            }
        } catch (error) {
            console.error('保存确认结果失败:', error);
        }
    }
    
    // 完成按钮点击事件
    document.getElementById('complete-btn').addEventListener('click', function() {
        window.location.href = '/history';
    });
});