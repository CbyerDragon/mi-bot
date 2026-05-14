document.addEventListener('DOMContentLoaded', function() {
    const form = document.getElementById('identity-form');
    const nameInput = document.getElementById('name');
    const studentIdInput = document.getElementById('student_id');
    const classNameInput = document.getElementById('class_name');
    const birthYearInput = document.getElementById('birth_year');
    const birthMonthInput = document.getElementById('birth_month');
    const sessionSelect = document.getElementById('session');

    function getURLParams() {
        const params = new URLSearchParams(window.location.search);
        return {
            name: params.get('name'),
            student_id: params.get('student_id'),
            class_name: params.get('class_name'),
            birthday: params.get('birthday'),
            session: params.get('session')
        };
    }

    function prefillForm() {
        const params = getURLParams();
        if (params.name) {
            nameInput.value = params.name;
        }
        if (params.student_id) {
            studentIdInput.value = params.student_id;
        }
        if (params.class_name) {
            classNameInput.value = params.class_name;
        }
        if (params.birthday && params.birthday.length === 6) {
            birthYearInput.value = params.birthday.substring(0, 4);
            birthMonthInput.value = params.birthday.substring(4, 6);
        }
        if (params.session) {
            sessionSelect.value = params.session;
        }
    }

    prefillForm();

    form.addEventListener('submit', function(e) {
        e.preventDefault();

        const name = document.getElementById('name').value.trim();
        const student_id = document.getElementById('student_id').value.trim();
        const class_name = document.getElementById('class_name').value.trim();
        const birth_year = document.getElementById('birth_year').value.trim();
        const birth_month = document.getElementById('birth_month').value.trim();
        const session = document.getElementById('session').value;

        if (!name || !student_id || !class_name || !birth_year || !birth_month || !session) {
            alert('请填写所有必填字段');
            return;
        }

        // 验证姓名：只能填写汉字（2-4个汉字）
        const nameRegex = /^[\u4e00-\u9fa5]{2,4}$/;
        if (!nameRegex.test(name)) {
            alert('姓名只能填写2-4个汉字');
            return;
        }

        // 验证学号：只能填写数字
        const studentIdRegex = /^\d+$/;
        if (!studentIdRegex.test(student_id)) {
            alert('学号只能填写数字');
            return;
        }

        // 验证班级：只能填写数字（1-40）
        const classNum = parseInt(class_name, 10);
        if (isNaN(classNum) || classNum < 1 || classNum > 40) {
            alert('班级只能填写1-40之间的数字');
            return;
        }

        if (birth_year.length !== 4 || !/^\d{4}$/.test(birth_year)) {
            alert('请输入正确的年份格式，例如2012');
            return;
        }

        if (!/^\d{1,2}$/.test(birth_month)) {
            alert('请输入正确的月份格式，例如1或01');
            return;
        }

        const month_num = parseInt(birth_month, 10);
        if (month_num < 1 || month_num > 12) {
            alert('请输入有效的月份（1-12）');
            return;
        }

        const birthday = birth_year + birth_month.padStart(2, '0');

        fetch('/api/identity/verify', {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json'
            },
            body: JSON.stringify({
                name: name,
                student_id: student_id,
                class_name: class_name,
                birthday: birthday,
                session: parseInt(session)
            })
        })
        .then(response => response.json())
        .then(data => {
            if (!data.valid) {
                alert(data.message || '验证失败');
                return;
            }

            // 保存当前用户信息
            localStorage.setItem('userInfo', JSON.stringify({
                name: name,
                student_id: student_id,
                class_name: class_name,
                birthday: birthday,
                session: parseInt(session)
            }));

            // 尝试从后端恢复历史数据
            if (data.saved_data) {
                // 恢复 userDetails（如果有）
                if (data.saved_data.user_info && data.saved_data.user_info.user_details) {
                    localStorage.setItem('userDetails', JSON.stringify(data.saved_data.user_info.user_details));
                }
                // 恢复 activityPlan（如果有）
                if (data.saved_data.activity_plan) {
                    localStorage.setItem('activityPlan', data.saved_data.activity_plan);
                }
            }

            if (parseInt(session) === 1) {
                // 第一次对话时，如果没有历史数据才清空 userDetails
                if (!data.saved_data || !data.saved_data.user_info || !data.saved_data.user_info.user_details) {
                    localStorage.removeItem('userDetails');
                }
                window.location.href = '/information';
            } else {
                window.location.href = `/chat${session}`;
            }
        })
        .catch(error => {
            console.error('验证失败:', error);
            alert('验证失败，请稍后重试');
        });
    });
});