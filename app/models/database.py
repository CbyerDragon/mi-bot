import sqlite3
import asyncio
from typing import List, Dict, Any, Optional
from datetime import datetime
from pathlib import Path

from app.models.models import Conversation, Message


class Database:
    def __init__(self, db_path: str = "mi_bot.db"):
        self.db_path = db_path
        self._init_db()
        # 初始化写入队列（延迟启动后台任务）
        self._write_queue = asyncio.Queue()
        self._writer_task = None
        self._shutdown_event = asyncio.Event()
    
    def _ensure_writer_started(self):
        """
        Ensure the background writer task is running.
        This is called lazily to avoid RuntimeError when the database is initialized
        before an event loop is running.
        """
        if self._writer_task is None or self._writer_task.done():
            self._writer_task = asyncio.create_task(self._background_writer())

    def _init_db(self):
        """
        Initialize the database schema.
        """
        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.cursor()
            
            # Create users table (optional, if we want user authentication later)
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS users (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            ''')
            
            # Create conversations table
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS conversations (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER,
                    session_id TEXT NOT NULL,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY (user_id) REFERENCES users (id)
                )
            ''')
            
            # Create messages table
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    conversation_id INTEGER NOT NULL,
                    role TEXT NOT NULL,  -- "user" or "assistant"
                    content TEXT NOT NULL,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY (conversation_id) REFERENCES conversations (id)
                )
            ''')
            
            conn.commit()

    async def _background_writer(self):
        """
        Background task that processes write operations from the queue.
        This ensures all write operations are serialized, avoiding SQLite lock contention.
        """
        while not self._shutdown_event.is_set():
            try:
                # 从队列获取写入任务，超时检查关闭信号
                task = await asyncio.wait_for(
                    self._write_queue.get(),
                    timeout=2.0
                )
            except asyncio.TimeoutError:
                continue
            
            try:
                operation = task['operation']
                sql = task['sql']
                params = task.get('params', ())
                callback = task.get('callback')
                
                with sqlite3.connect(self.db_path) as conn:
                    # 确保表结构存在（对于内存数据库很重要）
                    self._ensure_tables(conn)
                    
                    cursor = conn.cursor()
                    cursor.execute(sql, params)
                    
                    # 获取插入ID（用于INSERT操作）
                    if operation == 'insert':
                        result = cursor.lastrowid
                    elif operation == 'update' or operation == 'delete':
                        result = cursor.rowcount > 0
                    else:
                        result = None
                    
                    conn.commit()
                
                # 调用回调函数返回结果
                if callback:
                    callback(result)
            except Exception as e:
                print(f"Error in background writer: {e}")
            finally:
                self._write_queue.task_done()

    def _ensure_tables(self, conn):
        """
        Ensure all tables exist in the database.
        This is called before each write operation in the background writer.
        """
        cursor = conn.cursor()
        
        # Create users table
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')
        
        # Create conversations table
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS conversations (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER,
                session_id TEXT NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (user_id) REFERENCES users (id)
            )
        ''')
        
        # Create messages table
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                conversation_id INTEGER NOT NULL,
                role TEXT NOT NULL,
                content TEXT NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (conversation_id) REFERENCES conversations (id)
            )
        ''')
        
        conn.commit()

    def _enqueue_write(self, operation: str, sql: str, params: tuple = (), callback=None):
        """
        Enqueue a write operation.
        """
        # 确保后台写入任务已启动
        self._ensure_writer_started()
        
        self._write_queue.put_nowait({
            'operation': operation,
            'sql': sql,
            'params': params,
            'callback': callback
        })

    # ------------------------------
    # 同步方法（保持向后兼容）
    # ------------------------------

    def create_conversation(self, session_id: str, user_id: Optional[int] = None) -> int:
        """
        Create a new conversation and return its ID.
        """
        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.cursor()
            cursor.execute(
                "INSERT INTO conversations (user_id, session_id) VALUES (?, ?)",
                (user_id, session_id)
            )
            conversation_id = cursor.lastrowid
            conn.commit()
            return conversation_id

    def add_message(self, conversation_id: int, role: str, content: str) -> int:
        """
        Add a new message to a conversation and return its ID.
        """
        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.cursor()
            cursor.execute(
                "INSERT INTO messages (conversation_id, role, content) VALUES (?, ?, ?)",
                (conversation_id, role, content)
            )
            message_id = cursor.lastrowid
            
            # Update conversation's updated_at timestamp
            cursor.execute(
                "UPDATE conversations SET updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                (conversation_id,)
            )
            
            conn.commit()
            return message_id

    def delete_conversation(self, conversation_id: int) -> bool:
        """
        Delete a conversation and all its messages.
        """
        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.cursor()
            
            # Delete messages first
            cursor.execute(
                "DELETE FROM messages WHERE conversation_id = ?",
                (conversation_id,)
            )
            
            # Delete conversation
            cursor.execute(
                "DELETE FROM conversations WHERE id = ?",
                (conversation_id,)
            )
            
            success = cursor.rowcount > 0
            conn.commit()
            return success

    # ------------------------------
    # 异步方法（使用写入队列）
    # ------------------------------

    async def async_create_conversation(self, session_id: str, user_id: Optional[int] = None) -> int:
        """
        Async version: Create a new conversation and return its ID.
        Uses write queue to avoid SQLite lock contention.
        """
        result_future = asyncio.Future()
        
        def callback(result):
            if not result_future.done():
                result_future.set_result(result)
        
        self._enqueue_write(
            operation='insert',
            sql="INSERT INTO conversations (user_id, session_id) VALUES (?, ?)",
            params=(user_id, session_id),
            callback=callback
        )
        
        return await result_future

    async def async_add_message(self, conversation_id: int, role: str, content: str) -> int:
        """
        Async version: Add a new message to a conversation and return its ID.
        Uses write queue to avoid SQLite lock contention.
        """
        result_future = asyncio.Future()
        
        def callback(result):
            if not result_future.done():
                result_future.set_result(result)
        
        # 先插入消息
        self._enqueue_write(
            operation='insert',
            sql="INSERT INTO messages (conversation_id, role, content) VALUES (?, ?, ?)",
            params=(conversation_id, role, content),
            callback=callback
        )
        
        message_id = await result_future
        
        # 更新conversation的updated_at
        self._enqueue_write(
            operation='update',
            sql="UPDATE conversations SET updated_at = CURRENT_TIMESTAMP WHERE id = ?",
            params=(conversation_id,)
        )
        
        return message_id

    async def async_delete_conversation(self, conversation_id: int) -> bool:
        """
        Async version: Delete a conversation and all its messages.
        Uses write queue to avoid SQLite lock contention.
        """
        result_future = asyncio.Future()
        
        def callback(result):
            if not result_future.done():
                result_future.set_result(result)
        
        # 删除消息
        self._enqueue_write(
            operation='delete',
            sql="DELETE FROM messages WHERE conversation_id = ?",
            params=(conversation_id,)
        )
        
        # 删除对话
        self._enqueue_write(
            operation='delete',
            sql="DELETE FROM conversations WHERE id = ?",
            params=(conversation_id,),
            callback=callback
        )
        
        return await result_future

    # ------------------------------
    # 读取方法（保持同步，读取操作可以并发）
    # ------------------------------

    def get_conversation(self, conversation_id: int) -> Optional[Conversation]:
        """
        Get a conversation by ID, including all its messages.
        """
        with sqlite3.connect(self.db_path) as conn:
            # 确保表结构存在（对于内存数据库很重要）
            self._ensure_tables(conn)
            
            conn.row_factory = sqlite3.Row
            cursor = conn.cursor()
            
            # Get conversation
            cursor.execute(
                "SELECT id, user_id, session_id, created_at, updated_at FROM conversations WHERE id = ?",
                (conversation_id,)
            )
            conversation_row = cursor.fetchone()
            
            if not conversation_row:
                return None
            
            # Get messages
            cursor.execute(
                "SELECT id, conversation_id, role, content, created_at FROM messages WHERE conversation_id = ? ORDER BY created_at",
                (conversation_id,)
            )
            message_rows = cursor.fetchall()
            
            messages = []
            for row in message_rows:
                # Use Python 3.6 compatible date parsing
                created_at_str = row["created_at"]
                try:
                    # Try ISO format first
                    created_at = datetime.strptime(created_at_str, "%Y-%m-%d %H:%M:%S")
                except ValueError:
                    # Fallback to other formats if needed
                    created_at = datetime.now()
                
                messages.append(Message(
                    id=row["id"],
                    conversation_id=row["conversation_id"],
                    role=row["role"],
                    content=row["content"],
                    created_at=created_at
                ))
            
            # Parse conversation dates
            try:
                created_at = datetime.strptime(conversation_row["created_at"], "%Y-%m-%d %H:%M:%S")
                updated_at = datetime.strptime(conversation_row["updated_at"], "%Y-%m-%d %H:%M:%S")
            except ValueError:
                created_at = datetime.now()
                updated_at = datetime.now()
            
            return Conversation(
                id=conversation_row["id"],
                user_id=conversation_row["user_id"],
                session_id=conversation_row["session_id"],
                created_at=created_at,
                updated_at=updated_at,
                messages=messages
            )

    def get_conversations(self, user_id: Optional[int] = None) -> List[Dict[str, Any]]:
        """
        Get all conversations, optionally filtered by user ID.
        """
        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            cursor = conn.cursor()
            
            if user_id:
                cursor.execute(
                    "SELECT id, session_id, created_at, updated_at FROM conversations WHERE user_id = ? ORDER BY updated_at DESC",
                    (user_id,)
                )
            else:
                cursor.execute(
                    "SELECT id, session_id, created_at, updated_at FROM conversations ORDER BY updated_at DESC"
                )
            
            rows = cursor.fetchall()
            conversations = []
            for row in rows:
                conversations.append({
                    "id": row["id"],
                    "session_id": row["session_id"],
                    "created_at": row["created_at"],
                    "updated_at": row["updated_at"]
                })
            
            return conversations

    async def shutdown(self):
        """
        Shutdown the background writer task gracefully.
        """
        self._shutdown_event.set()
        await self._write_queue.join()
        self._writer_task.cancel()
        try:
            await self._writer_task
        except asyncio.CancelledError:
            pass
