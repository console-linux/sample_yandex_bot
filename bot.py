from telegram import Update, ReplyKeyboardMarkup, ReplyKeyboardRemove
from telegram.ext import (
    Application, CommandHandler, MessageHandler, filters,
    ContextTypes, ConversationHandler
)
from datetime import datetime, time
import logging
import asyncio
import pandas as pd
from database import CSVDatabase
from config import BOT_TOKEN, ADMIN_CHAT_ID, USERS_CSV, MAX_LOGIN_ATTEMPTS

# Configure logging
logging.basicConfig(
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    level=logging.INFO
)
logger = logging.getLogger(__name__)

# Conversation states
LOGIN, PASSWORD = range(2)


class AuthBot:
    def __init__(self, token):
        self.token = token
        self.db = CSVDatabase(USERS_CSV)
        self.login_attempts = {}  # Track login attempts in memory
        self.application = Application.builder().token(token).build()
        self.setup_handlers()

    def setup_handlers(self):
        """Setup all bot handlers"""
        # Conversation handler for login
        conv_handler = ConversationHandler(
            entry_points=[CommandHandler('start', self.start)],
            states={
                LOGIN: [MessageHandler(filters.TEXT & ~filters.COMMAND, self.get_login)],
                PASSWORD: [MessageHandler(filters.TEXT & ~filters.COMMAND, self.get_password)],
            },
            fallbacks=[CommandHandler('cancel', self.cancel)],
        )

        # Command handlers
        self.application.add_handler(conv_handler)
        self.application.add_handler(CommandHandler("menu", self.show_menu))
        self.application.add_handler(CommandHandler("status", self.check_status))
        self.application.add_handler(CommandHandler("logout", self.logout))

        # Message handlers for menu buttons
        self.application.add_handler(
            MessageHandler(filters.Regex("^(✅ Могу прийти|❌ Не могу прийти)$"), self.handle_attendance))
        self.application.add_handler(MessageHandler(filters.Regex("^(📊 Мой статус)$"), self.check_status))

        # Admin commands
        self.application.add_handler(CommandHandler("admin_stats", self.admin_stats))
        self.application.add_handler(CommandHandler("create_user", self.create_user))

        # Error handler
        self.application.add_error_handler(self.error_handler)

    async def start(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
        """Start command - check if user is already logged in"""
        chat_id = update.effective_chat.id

        user = self.db.get_user_by_chat_id(chat_id)
        if user and user.get('is_logged_in'):
            await self.show_menu(update, context)
            return ConversationHandler.END

        # Check login attempts
        attempts = self.login_attempts.get(chat_id, 0)
        if attempts >= MAX_LOGIN_ATTEMPTS:
            await update.message.reply_text(
                "❌ Слишком много неудачных попыток входа. Попробуйте позже."
            )
            return ConversationHandler.END

        await update.message.reply_text(
            "🔐 Добро пожаловать! Для входа в систему введите ваш логин:",
            reply_markup=ReplyKeyboardRemove()
        )
        return LOGIN

    async def get_login(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
        """Get login from user"""
        login = update.message.text.strip()
        context.user_data['login'] = login

        await update.message.reply_text(
            "🔑 Теперь введите ваш пароль:",
            reply_markup=ReplyKeyboardRemove()
        )
        return PASSWORD

    async def get_password(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
        """Get password and authenticate user"""
        password = update.message.text
        login = context.user_data.get('login')
        chat_id = update.effective_chat.id

        # Authenticate user
        if self.db.authenticate_user(login, password):
            # Update session
            self.db.update_session(login, chat_id, True)
            self.login_attempts[chat_id] = 0  # Reset attempts

            await update.message.reply_text(
                "✅ Вход выполнен успешно!",
                reply_markup=ReplyKeyboardRemove()
            )
            await self.show_menu(update, context)
            return ConversationHandler.END
        else:
            # Record failed attempt
            self.login_attempts[chat_id] = self.login_attempts.get(chat_id, 0) + 1
            attempts = self.login_attempts[chat_id]
            remaining_attempts = MAX_LOGIN_ATTEMPTS - attempts

            if remaining_attempts > 0:
                await update.message.reply_text(
                    f"❌ Неверный логин или пароль. Осталось попыток: {remaining_attempts}\n"
                    f"Попробуйте еще раз. Введите логин:"
                )
                return LOGIN
            else:
                await update.message.reply_text(
                    "❌ Слишком много неудачных попыток входа. Попробуйте позже."
                )
                return ConversationHandler.END

    async def show_menu(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        """Show main menu for logged in users"""
        chat_id = update.effective_chat.id

        user = self.db.get_user_by_chat_id(chat_id)
        if not user or not user.get('is_logged_in'):
            await update.message.reply_text(
                "❌ Вы не авторизованы. Используйте /start для входа."
            )
            return

        keyboard = [
            ["✅ Могу прийти", "❌ Не могу прийти"],
            ["📊 Мой статус"]
        ]
        reply_markup = ReplyKeyboardMarkup(keyboard, resize_keyboard=True)

        status = "✅ Можете прийти" if user.get('canCome') else "❌ Не можете прийти"

        await update.message.reply_text(
            f"👋 Добро пожаловать, {user['login']}!\n"
            f"📊 Ваш текущий статус: {status}\n\n"
            f"Выберите действие:",
            reply_markup=reply_markup
        )

    async def handle_attendance(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        """Handle attendance status updates"""
        chat_id = update.effective_chat.id
        text = update.message.text

        user = self.db.get_user_by_chat_id(chat_id)
        if not user or not user.get('is_logged_in'):
            await update.message.reply_text("❌ Сначала выполните вход через /start")
            return

        can_come = text == "✅ Могу прийти"
        success = self.db.update_attendance(chat_id, can_come)

        if success:
            status = "✅ Можете прийти" if can_come else "❌ Не можете прийти"
            await update.message.reply_text(f"✅ Статус обновлен: {status}")
        else:
            await update.message.reply_text("❌ Ошибка обновления статуса")

    async def check_status(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        """Check user status"""
        chat_id = update.effective_chat.id

        user = self.db.get_user_by_chat_id(chat_id)
        if not user or not user.get('is_logged_in'):
            await update.message.reply_text("❌ Вы не авторизованы.")
            return

        status = "✅ Можете прийти" if user.get('canCome') else "❌ Не можете прийти"
        last_active = user.get('last_activity', 'Неизвестно')
        if last_active and not pd.isna(last_active):
            try:
                last_active = datetime.fromisoformat(last_active).strftime("%Y-%m-%d %H:%M")
            except:
                pass

        await update.message.reply_text(
            f"📊 Ваш статус:\n"
            f"👤 Логин: {user['login']}\n"
            f"📅 Статус посещения: {status}\n"
            f"⏰ Последняя активность: {last_active}"
        )

    async def logout(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        """Logout user"""
        chat_id = update.effective_chat.id
        success = self.db.logout_user(chat_id)

        if success:
            await update.message.reply_text(
                "✅ Вы вышли из системы. Для входа используйте /start",
                reply_markup=ReplyKeyboardRemove()
            )
        else:
            await update.message.reply_text("❌ Ошибка при выходе из системы")

    async def cancel(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
        """Cancel the conversation"""
        await update.message.reply_text(
            "❌ Операция отменена.",
            reply_markup=ReplyKeyboardRemove()
        )
        return ConversationHandler.END

    async def admin_stats(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        """Admin command to get statistics"""
        chat_id = update.effective_chat.id

        if chat_id != ADMIN_CHAT_ID:
            await update.message.reply_text("❌ Недостаточно прав.")
            return

        # Get top 30 users who can come
        top_users = self.db.get_top_users(30)

        if not top_users:
            message = "📊 Нет пользователей, которые могут прийти."
        else:
            message = "📊 Топ 30 пользователей, которые могут прийти:\n\n"
            for i, user in enumerate(top_users, 1):
                status = "✅ Готов прийти" if user['canCome'] else "❌ Не может"
                message += f"{i}. {user['login']} - {status}\n"

        await update.message.reply_text(message)

    async def create_user(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        """Admin command to create new user"""
        chat_id = update.effective_chat.id

        if chat_id != ADMIN_CHAT_ID:
            await update.message.reply_text("❌ Недостаточно прав.")
            return

        if len(context.args) != 2:
            await update.message.reply_text("❌ Использование: /create_user логин пароль")
            return

        login, password = context.args
        success = self.db.create_user(login, password)

        if success:
            await update.message.reply_text(f"✅ Пользователь {login} создан успешно!")
        else:
            await update.message.reply_text(f"❌ Ошибка создания пользователя {login}")

    async def send_weekly_report(self, context: ContextTypes.DEFAULT_TYPE) -> None:
        """Send weekly report to admin - ONLY users who can come"""
        try:
            top_users = self.db.get_top_users(30)

            if not top_users:
                message = "📊 На этой неделе нет пользователей, которые могут прийти."
            else:
                message = "📊 Топ 30 пользователей, которые могут прийти на этой неделе:\n\n"
                for i, user in enumerate(top_users, 1):
                    status = "✅ Готов прийти" if user['canCome'] else "❌ Не может"
                    message += f"{i}. {user['login']} - {status}\n"

            await context.bot.send_message(chat_id=ADMIN_CHAT_ID, text=message)
            logger.info("Weekly report sent to admin")

        except Exception as e:
            logger.error(f"Error sending weekly report: {e}")

    async def cleanup_sessions(self, context: ContextTypes.DEFAULT_TYPE) -> None:
        """Clean up old sessions"""
        self.db.cleanup_old_sessions()
        logger.info("Old sessions cleaned up")

    async def error_handler(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        """Handle errors"""
        logger.error(f"Exception while handling an update: {context.error}")

    def setup_scheduler(self):
        """Setup scheduled tasks"""
        job_queue = self.application.job_queue

        if job_queue:
            # Send weekly report every Saturday at 00:00
            job_queue.run_daily(
                self.send_weekly_report,
                time=time(hour=0, minute=0, second=0),
                days=(5,),  # Saturday
                name="weekly_report"
            )

            # Cleanup sessions every hour
            job_queue.run_repeating(
                self.cleanup_sessions,
                interval=3600,
                name="session_cleanup"
            )

    def run(self):
        """Start the bot"""
        self.setup_scheduler()
        logger.info("Bot starting with CSV database...")
        self.application.run_polling()


def main():
    """Main function"""
    if BOT_TOKEN == 'YOUR_BOT_TOKEN_HERE':
        print("❌ Please set your BOT_TOKEN in config.py or environment variables")
        return

    bot = AuthBot(BOT_TOKEN)
    bot.run()


if __name__ == '__main__':
    main()