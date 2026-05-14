// -------------------------
// History page functionality
// -------------------------

// -------------------------
// Event listeners
// -------------------------

document.addEventListener('DOMContentLoaded', function() {
    // Check if user info is saved
    const savedInfo = localStorage.getItem('userInfo');
    if (!savedInfo) {
        // No user info, redirect to chat page
        window.location.href = '/chat';
        return;
    }
    
    const userInfo = JSON.parse(savedInfo);
    
    // Add user info to page title
    document.querySelector('h2').textContent = `对话历史 - ${userInfo.name}`;
    
    // Refresh conversations with user info
    refreshConversations(userInfo);
});

function refreshConversations(userInfo) {
    const conversationsList = document.getElementById('conversations-list');
    
    // Show loading
    conversationsList.innerHTML = '<p>加载中...</p>';
    
    // Fetch conversations with user info
    fetch(`/api/conversations?name=${encodeURIComponent(userInfo.name)}&student_id=${encodeURIComponent(userInfo.student_id)}`)
    .then(response => response.json())
    .then(data => {
        // Clear loading
        conversationsList.innerHTML = '';
        
        if (data.conversations && data.conversations.length > 0) {
            const ul = document.createElement('ul');
            
            data.conversations.forEach(conversation => {
                const li = document.createElement('li');
                li.innerHTML = `
                    <div class="conversation-item">
                        <h3>对话 ${conversation.id}</h3>
                        <p>创建时间: ${conversation.created_at}</p>
                        <p>更新时间: ${conversation.updated_at}</p>
                        <button class="view-btn" data-id="${conversation.id}">查看详情</button>
                        <button class="delete-btn" data-id="${conversation.id}">删除</button>
                    </div>
                    <div class="conversation-details" id="details-${conversation.id}">
                        <!-- Details will be loaded here -->
                    </div>
                `;
                ul.appendChild(li);
            });
            
            conversationsList.appendChild(ul);
            
            // Add event listeners to view buttons
            const viewButtons = document.querySelectorAll('.view-btn');
            viewButtons.forEach(button => {
                button.addEventListener('click', function() {
                    const conversationId = this.getAttribute('data-id');
                    loadConversationDetails(conversationId);
                });
            });

            // Add event listeners to delete buttons
            const deleteButtons = document.querySelectorAll('.delete-btn');
            deleteButtons.forEach(button => {
                button.addEventListener('click', function() {
                    const conversationId = this.getAttribute('data-id');
                    deleteConversation(conversationId);
                });
            });
        } else {
            conversationsList.innerHTML = '<p>暂无对话历史</p>';
        }
    })
    .catch(error => {
        console.error('Error:', error);
        conversationsList.innerHTML = '<p>加载失败，请稍后再试。</p>';
    });
}

// -------------------------
// Functions
// -------------------------

function loadConversationDetails(conversationId) {
    const detailsDiv = document.getElementById(`details-${conversationId}`);
    
    // Toggle details visibility
    if (detailsDiv.classList.contains('show')) {
        detailsDiv.classList.remove('show');
        detailsDiv.innerHTML = '';
        return;
    }

    // Show loading
    detailsDiv.innerHTML = '<p>加载中...</p>';
    detailsDiv.classList.add('show');

    // Fetch conversation details
    fetch(`/api/conversation/${conversationId}`)
    .then(response => response.json())
    .then(data => {
        // Clear loading
        detailsDiv.innerHTML = '';

        // Add messages
        data.messages.forEach(message => {
            const messageDiv = document.createElement('div');
            messageDiv.classList.add('message', message.role);
            messageDiv.innerHTML = `<p>${message.content}</p>`;
            detailsDiv.appendChild(messageDiv);
        });
    })
    .catch(error => {
        console.error('Error:', error);
        detailsDiv.innerHTML = '<p>加载失败，请稍后再试。</p>';
    });
}

function deleteConversation(conversationId) {
    if (!confirm('确定要删除这个对话吗？')) {
        return;
    }

    // Delete conversation
    fetch(`/api/conversation/${conversationId}`, {
        method: 'DELETE'
    })
    .then(response => response.json())
    .then(data => {
        // Remove conversation from list
        const conversationItem = document.querySelector(`[data-id="${conversationId}"]`).closest('li');
        conversationItem.remove();

        // Show success message
        alert('对话已删除');
    })
    .catch(error => {
        console.error('Error:', error);
        alert('删除失败，请稍后再试。');
    });
}