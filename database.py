import pandas as pd
import bcrypt
import os
from datetime import datetime
import logging

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


class CSVDatabase:
    def __init__(self, csv_file):
        self.csv_file = csv_file
        self.init_csv()

    def init_csv(self):
        """Initialize CSV file with required columns if it doesn't exist"""
        if not os.path.exists(self.csv_file):
            df = pd.DataFrame(columns=[
                'login',
                'password',
                'canCome',
                'score',
                'telegram_chat_id',
                'is_logged_in',
                'last_activity',
                'login_time'
            ])
            df.to_csv(self.csv_file, index=False)
            logger.info(f"Created new CSV file: {self.csv_file}")

    def read_csv(self):
        """Read CSV file into DataFrame"""
        try:
            return pd.read_csv(self.csv_file)
        except (pd.errors.EmptyDataError, pd.errors.ParserError):
            return pd.DataFrame(columns=[
                'login', 'password', 'canCome', 'score',
                'telegram_chat_id', 'is_logged_in', 'last_activity', 'login_time'
            ])

    def write_csv(self, df):
        """Write DataFrame to CSV file"""
        df.to_csv(self.csv_file, index=False)

    def hash_password(self, password):
        """Hash password using bcrypt"""
        return bcrypt.hashpw(password.encode('utf-8'), bcrypt.gensalt()).decode('utf-8')

    def verify_password(self, password, password_hash):
        """Verify password against hash"""
        try:
            return bcrypt.checkpw(password.encode('utf-8'), password_hash.encode('utf-8'))
        except Exception:
            return False

    def create_user(self, login, password):
        """Create new user"""
        df = self.read_csv()

        # Check if user already exists
        if login in df['login'].values:
            return False

        # Create new user
        new_user = {
            'login': login,
            'password': self.hash_password(password),
            'canCome': False,
            'score': 0,  # Ignore score as requested
            'telegram_chat_id': None,
            'is_logged_in': False,
            'last_activity': None,
            'login_time': None
        }

        df = pd.concat([df, pd.DataFrame([new_user])], ignore_index=True)
        self.write_csv(df)
        logger.info(f"Created user: {login}")
        return True

    def authenticate_user(self, login, password):
        """Authenticate user"""
        df = self.read_csv()
        user = df[df['login'] == login]

        if user.empty:
            return False

        password_hash = user.iloc[0]['password']
        return self.verify_password(password, password_hash)

    def update_session(self, login, telegram_chat_id, is_logged_in=True):
        """Update user session"""
        df = self.read_csv()
        now = datetime.now().isoformat()

        mask = df['login'] == login
        if not mask.any():
            return False

        df.loc[mask, 'telegram_chat_id'] = telegram_chat_id
        df.loc[mask, 'is_logged_in'] = is_logged_in
        df.loc[mask, 'last_activity'] = now

        if is_logged_in:
            df.loc[mask, 'login_time'] = now
            df.loc[mask, 'canCome'] = True  # Default to True when logging in

        self.write_csv(df)
        return True

    def get_user_by_chat_id(self, telegram_chat_id):
        """Get user by Telegram chat ID"""
        df = self.read_csv()
        user = df[df['telegram_chat_id'] == telegram_chat_id]

        if user.empty:
            return None

        return user.iloc[0].to_dict()

    def get_user_by_login(self, login):
        """Get user by login"""
        df = self.read_csv()
        user = df[df['login'] == login]

        if user.empty:
            return None

        return user.iloc[0].to_dict()

    def update_attendance(self, telegram_chat_id, can_come):
        """Update user's attendance status"""
        df = self.read_csv()
        mask = df['telegram_chat_id'] == telegram_chat_id

        if not mask.any():
            return False

        df.loc[mask, 'canCome'] = can_come
        df.loc[mask, 'last_activity'] = datetime.now().isoformat()
        self.write_csv(df)
        return True

    def logout_user(self, telegram_chat_id):
        """Logout user"""
        df = self.read_csv()
        mask = df['telegram_chat_id'] == telegram_chat_id

        if not mask.any():
            return False

        df.loc[mask, 'is_logged_in'] = False
        self.write_csv(df)
        return True

    def get_top_users(self, limit=30):
        """Get top users sorted by score (ignoring score as requested, using canCome=True)"""
        df = self.read_csv()

        # Filter users who can come and are logged in
        ready_users = df[(df['canCome'] == True) & (df['is_logged_in'] == True)]

        # Sort by score (though we ignore it, keeping the structure)
        top_users = ready_users.sort_values('score', ascending=False).head(limit)

        result = []
        for _, user in top_users.iterrows():
            result.append({
                'login': user['login'],
                'canCome': user['canCome'],
                'score': user['score']
            })

        return result

    def get_all_active_users(self):
        """Get all active users for admin stats"""
        df = self.read_csv()
        active_users = df[df['is_logged_in'] == True]
        return active_users.to_dict('records')

    def cleanup_old_sessions(self):
        """Clean up old sessions - simple implementation for CSV"""
        # For CSV, we'll just logout users with very old activity
        df = self.read_csv()
        now = datetime.now()

        def is_old_session(last_activity):
            if pd.isna(last_activity):
                return True
            try:
                last_activity_dt = datetime.fromisoformat(last_activity)
                return (now - last_activity_dt).days > 1
            except:
                return True

        old_sessions_mask = df['last_activity'].apply(is_old_session)
        df.loc[old_sessions_mask, 'is_logged_in'] = False
        self.write_csv(df)