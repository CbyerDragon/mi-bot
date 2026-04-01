document.addEventListener('DOMContentLoaded', function() {
    const form = document.getElementById('information-form');
    
    form.addEventListener('submit', async function(e) {
        e.preventDefault();
        
        const height = document.getElementById('height').value;
        const weight = document.getElementById('weight').value;
        const age = document.getElementById('age').value;
        const gender = document.getElementById('gender').value;
        const activity = document.getElementById('activity').value;
        const time = document.getElementById('time').value;
        
        if (!height || !weight || !age || !gender || !activity || !time) {
            alert('请填写所有必填字段');
            return;
        }
        
        // 计算BMI
        const heightInMeters = parseFloat(height) / 100;
        const weightInKg = parseFloat(weight);
        const bmi = weightInKg / (heightInMeters * heightInMeters);
        
        // 构建用户详细信息
        const userDetails = {
            height: height,
            weight: weight,
            age: age,
            gender: gender,
            activity: activity,
            time: time,
            bmi: bmi.toFixed(2)
        };
        
        // 从localStorage获取用户基本信息
        const userInfo = JSON.parse(localStorage.getItem('userInfo') || '{}');
        
        // 保存信息到后端
        try {
            const response = await fetch('/api/information/save', {
                method: 'POST',
                headers: {
                    'Content-Type': 'application/json'
                },
                body: JSON.stringify({
                    userInfo: userInfo,
                    userDetails: userDetails
                })
            });
            
            const data = await response.json();
            if (data.success) {
                // 保存到localStorage
                localStorage.setItem('userDetails', JSON.stringify(userDetails));
                // 跳转到聊天页面
                window.location.href = '/chat1';
            } else {
                alert('保存信息失败: ' + data.message);
            }
        } catch (error) {
            console.error('保存信息失败:', error);
            alert('保存信息失败，请稍后重试');
        }
    });
});