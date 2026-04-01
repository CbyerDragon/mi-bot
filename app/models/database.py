import sqlite3
from typing import List, Dict, Any, Optional
from datetime import datetime
from pathlib import Path

from app.models.models import Conversation, Message


class Database:
    def __init__(self, db_path: str = "mi_bot.db"):
        self.db_path = db_path
        self._init_db()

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

    def get_conversation(self, conversation_id: int) -> Optional[Conversation]:
        """
        Get a conversation by ID, including all its messages.
        """
        with sqlite3.connect(self.db_path) as conn:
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