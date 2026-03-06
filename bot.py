import discord
from discord.ext import commands, tasks
import asyncio
import sqlite3
import json
import os
from datetime import datetime, time
import logging
import threading

logging.basicConfig(level=logging.INFO)

# ==================== الإعدادات ====================
OWNER_ID = 781233273665617921  # ايدي حسابك
DB_NAME = "voice_accounts.db"
TOKEN = os.getenv('MTQ3OTQ1MDQ4Mjc2OTUyNjg0Ng.Gi0WKo.pMaT-r0_yBJB0TQgSGYFzvnyGd717XTb7GXYaY')  # توكن البوت من متغيرات البيئة

# قائمة المسموح لهم (غير المالك)
ALLOWED_USERS = [OWNER_ID]

# ==================== قاعدة البيانات ====================
def init_db():
    conn = sqlite3.connect(DB_NAME)
    c = conn.cursor()
    
    # جدول الحسابات (التوكنات)
    c.execute('''
        CREATE TABLE IF NOT EXISTS accounts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            token TEXT UNIQUE NOT NULL,
            guild_id TEXT,
            channel_id TEXT,
            start_hour INTEGER DEFAULT 1,
            start_minute INTEGER DEFAULT 0,
            end_hour INTEGER DEFAULT 12,
            end_minute INTEGER DEFAULT 0,
            is_active INTEGER DEFAULT 0,
            is_connected INTEGER DEFAULT 0,
            last_online TEXT,
            nickname TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    ''')
    
    # جدول الصلاحيات
    c.execute('''
        CREATE TABLE IF NOT EXISTS permissions (
            user_id TEXT PRIMARY KEY,
            can_control INTEGER DEFAULT 1,
            added_by TEXT,
            added_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    ''')
    
    # إضافة المالك
    c.execute("INSERT OR IGNORE INTO permissions (user_id, can_control) VALUES (?, 1)", (str(OWNER_ID),))
    
    conn.commit()
    conn.close()

# ==================== دوال قاعدة البيانات ====================
def get_all_accounts():
    conn = sqlite3.connect(DB_NAME)
    c = conn.cursor()
    c.execute("SELECT * FROM accounts")
    accounts = c.fetchall()
    conn.close()
    return accounts

def get_account(acc_id):
    conn = sqlite3.connect(DB_NAME)
    c = conn.cursor()
    c.execute("SELECT * FROM accounts WHERE id = ?", (acc_id,))
    account = c.fetchone()
    conn.close()
    return account

def add_account(token, guild_id=None, channel_id=None):
    conn = sqlite3.connect(DB_NAME)
    c = conn.cursor()
    try:
        c.execute('''
            INSERT INTO accounts (token, guild_id, channel_id)
            VALUES (?, ?, ?)
        ''', (token, guild_id, channel_id))
        conn.commit()
        return True
    except sqlite3.IntegrityError:
        return False
    finally:
        conn.close()

def update_account(acc_id, guild_id, channel_id, sh, sm, eh, em):
    conn = sqlite3.connect(DB_NAME)
    c = conn.cursor()
    c.execute('''
        UPDATE accounts 
        SET guild_id = ?, channel_id = ?, 
            start_hour = ?, start_minute = ?,
            end_hour = ?, end_minute = ?
        WHERE id = ?
    ''', (guild_id, channel_id, sh, sm, eh, em, acc_id))
    conn.commit()
    conn.close()

def delete_account(acc_id):
    conn = sqlite3.connect(DB_NAME)
    c = conn.cursor()
    c.execute("DELETE FROM accounts WHERE id = ?", (acc_id,))
    conn.commit()
    conn.close()

def update_account_status(acc_id, is_connected, last_online=None):
    conn = sqlite3.connect(DB_NAME)
    c = conn.cursor()
    if last_online:
        c.execute('''
            UPDATE accounts 
            SET is_connected = ?, last_online = ?
            WHERE id = ?
        ''', (is_connected, last_online, acc_id))
    else:
        c.execute('''
            UPDATE accounts 
            SET is_connected = ?
            WHERE id = ?
        ''', (is_connected, acc_id))
    conn.commit()
    conn.close()

def set_account_active(acc_id, is_active):
    conn = sqlite3.connect(DB_NAME)
    c = conn.cursor()
    c.execute("UPDATE accounts SET is_active = ? WHERE id = ?", (is_active, acc_id))
    conn.commit()
    conn.close()

def get_active_accounts():
    conn = sqlite3.connect(DB_NAME)
    c = conn.cursor()
    c.execute("SELECT * FROM accounts WHERE is_active = 1")
    accounts = c.fetchall()
    conn.close()
    return accounts

# ==================== دوال الصلاحيات ====================
def has_permission(user_id):
    if user_id == OWNER_ID:
        return True
    conn = sqlite3.connect(DB_NAME)
    c = conn.cursor()
    c.execute("SELECT * FROM permissions WHERE user_id = ? AND can_control = 1", (str(user_id),))
    result = c.fetchone()
    conn.close()
    return result is not None

def add_permission(user_id, added_by):
    conn = sqlite3.connect(DB_NAME)
    c = conn.cursor()
    c.execute('''
        INSERT OR REPLACE INTO permissions (user_id, can_control, added_by)
        VALUES (?, 1, ?)
    ''', (str(user_id), str(added_by)))
    conn.commit()
    conn.close()

def remove_permission(user_id):
    if str(user_id) == str(OWNER_ID):
        return False
    conn = sqlite3.connect(DB_NAME)
    c = conn.cursor()
    c.execute("DELETE FROM permissions WHERE user_id = ?", (str(user_id),))
    conn.commit()
    conn.close()
    return True

def get_all_permissions():
    conn = sqlite3.connect(DB_NAME)
    c = conn.cursor()
    c.execute("SELECT user_id FROM permissions WHERE can_control = 1")
    perms = c.fetchall()
    conn.close()
    return perms

# ==================== مدير الحسابات (Self-bots) ====================
class AccountManager:
    def __init__(self, bot):
        self.bot = bot
        self.clients = {}  # account_id -> discord client
        self.tasks = {}    # account_id -> asyncio task
    
    async def start_account(self, acc_id, token, guild_id, channel_id):
        """تشغيل حساب معين كـ self-bot"""
        if acc_id in self.clients:
            return False
        
        try:
            # إنشاء client جديد (self_bot=True)
            intents = discord.Intents.default()
            client = discord.Client(intents=intents, self_bot=True)
            
            @client.event
            async def on_ready():
                logging.info(f"✅ Self-bot {acc_id}: {client.user} connected!")
                update_account_status(acc_id, 1, datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
                
                # الدخول للروم الصوتي
                await self.join_voice(client, acc_id, guild_id, channel_id)
            
            @client.event
            async def on_voice_state_update(user, before, after):
                # إعادة الاتصال إذا انقطع
                if user == client.user:
                    if before.channel and not after.channel:
                        logging.info(f"Self-bot {acc_id}: Disconnected, reconnecting...")
                        await asyncio.sleep(5)
                        await self.join_voice(client, acc_id, guild_id, channel_id)
            
            # بدء التشغيل
            task = asyncio.create_task(client.start(token))
            self.clients[acc_id] = client
            self.tasks[acc_id] = task
            
            set_account_active(acc_id, 1)
            return True
            
        except Exception as e:
            logging.error(f"Error starting account {acc_id}: {e}")
            return False
    
    async def join_voice(self, client, acc_id, guild_id, channel_id):
        """الدخول للروم الصوتي مع mute + deafen"""
        try:
            guild = client.get_guild(int(guild_id))
            if guild:
                channel = guild.get_channel(int(channel_id))
                if channel:
                    await channel.connect(self_mute=True, self_deaf=True)
                    logging.info(f"Self-bot {acc_id}: Joined voice channel")
        except Exception as e:
            logging.error(f"Voice join error {acc_id}: {e}")
    
    async def stop_account(self, acc_id):
        """إيقاف حساب معين"""
        if acc_id in self.clients:
            client = self.clients[acc_id]
            await client.close()
            del self.clients[acc_id]
            if acc_id in self.tasks:
                self.tasks[acc_id].cancel()
                del self.tasks[acc_id]
            set_account_active(acc_id, 0)
            update_account_status(acc_id, 0)
            return True
        return False
    
    async def stop_all(self):
        """إيقاف كل الحسابات"""
        for acc_id in list(self.clients.keys()):
            await self.stop_account(acc_id)
    
    def get_status(self, acc_id):
        """حالة حساب"""
        return acc_id in self.clients

# ==================== إعدادات البوت الرئيسي ====================
intents = discord.Intents.default()
intents.message_content = True
intents.members = True

bot = commands.Bot(command_prefix='!', intents=intents, help_command=None)
account_manager = AccountManager(bot)

# ==================== مهمة فحص الأوقات ====================
@tasks.loop(minutes=1)
async def check_time_schedule():
    """فحص أوقات التشغيل كل دقيقة"""
    now = datetime.now().time()
    accounts = get_all_accounts()
    
    for acc in accounts:
        acc_id, token, guild_id, channel_id, sh, sm, eh, em, is_active, is_connected, _, _, _ = acc
        
        # تخطي إذا ما في سيرفر أو روم
        if not guild_id or not channel_id:
            continue
        
        start_t = time(sh, sm)
        end_t = time(eh, em)
        
        # التحقق إذا كان الوقت الحالي ضمن النطاق
        if start_t <= now <= end_t:
            if not account_manager.get_status(acc_id):
                logging.info(f"Starting scheduled account {acc_id}")
                await account_manager.start_account(acc_id, token, guild_id, channel_id)
        else:
            if account_manager.get_status(acc_id):
                logging.info(f"Stopping scheduled account {acc_id}")
                await account_manager.stop_account(acc_id)

# ==================== أحداث البوت ====================
@bot.event
async def on_ready():
    print(f'✅ Main Bot: {bot.user} is online!')
    init_db()
    check_time_schedule.start()
    await bot.change_presence(activity=discord.Game(name="!config"))

# ==================== التحقق من الصلاحية ====================
def is_authorized():
    async def predicate(ctx):
        if has_permission(ctx.author.id):
            return True
        await ctx.send("❌ ليس لديك صلاحية استخدام هذا الأمر!")
        return False
    return commands.check(predicate)

# ==================== أوامر البوت الرئيسي ====================
@bot.command(name='config')
@is_authorized()
async def config_menu(ctx):
    """عرض قائمة التحكم الرئيسية"""
    embed = discord.Embed(
        title="🎮 لوحة التحكم - Voice Account Manager",
        description="اختر من القائمة أدناه:",
        color=discord.Color.blue()
    )
    embed.add_field(name="📋 1. عرض الحسابات", value="`!list`", inline=False)
    embed.add_field(name="➕ 2. إضافة حساب", value="`!add [token] [guild_id?] [channel_id?]`", inline=False)
    embed.add_field(name="⚙️ 3. إعدادات حساب", value="`!setup [رقم]`", inline=False)
    embed.add_field(name="▶️ 4. تشغيل حساب", value="`!start [رقم]`", inline=False)
    embed.add_field(name="⏹️ 5. إيقاف حساب", value="`!stop [رقم]`", inline=False)
    embed.add_field(name="🗑️ 6. حذف حساب", value="`!remove [رقم]`", inline=False)
    embed.add_field(name="👑 7. إدارة الصلاحيات", value="`!perms`", inline=False)
    
    await ctx.author.send(embed=embed)
    if ctx.guild:
        await ctx.send("✅ تم إرسال لوحة التحكم في الخاص!")

@bot.command(name='list')
@is_authorized()
async def list_accounts(ctx):
    """عرض قائمة الحسابات"""
    accounts = get_all_accounts()
    
    if not accounts:
        return await ctx.author.send("📭 لا يوجد حسابات مضافة بعد!")
    
    embed = discord.Embed(
        title="📋 قائمة الحسابات",
        color=discord.Color.green()
    )
    
    for acc in accounts:
        acc_id, token, guild_id, channel_id, sh, sm, eh, em, is_active, is_connected, last_online, nickname, _ = acc
        
        # تحديد الحالة
        if account_manager.get_status(acc_id):
            status = "🟢 متصل"
        elif is_active:
            status = "🟡 قيد التشغيل"
        else:
            status = "⚫ متوقف"
        
        embed.add_field(
            name=f"الحساب #{acc_id}",
            value=f"**التوكن:** `{token[:15]}...`\n"
                  f"**السيرفر:** {guild_id or 'غير محدد'}\n"
                  f"**الروم:** {channel_id or 'غير محدد'}\n"
                  f"**وقت التشغيل:** {sh:02d}:{sm:02d} - {eh:02d}:{em:02d}\n"
                  f"**الحالة:** {status}\n"
                  f"**آخر اتصال:** {last_online or 'لم يتصل بعد'}",
            inline=False
        )
    
    await ctx.author.send(embed=embed)

@bot.command(name='add')
@is_authorized()
async def add_account_cmd(ctx, token: str, guild_id: str = None, channel_id: str = None):
    """إضافة حساب جديد"""
    if add_account(token, guild_id, channel_id):
        await ctx.author.send(f"✅ تم إضافة الحساب بنجاح!\n"
                             f"لإعدادات متقدمة استخدم: `!setup [رقم الحساب]`")
    else:
        await ctx.author.send("❌ فشل الإضافة! التوكن موجود مسبقاً")

@bot.command(name='setup')
@is_authorized()
async def setup_account(ctx, acc_id: int):
    """إعدادات حساب معين"""
    account = get_account(acc_id)
    
    if not account:
        return await ctx.author.send("❌ الحساب غير موجود!")
    
    embed = discord.Embed(
        title=f"⚙️ إعدادات الحساب #{acc_id}",
        color=discord.Color.orange()
    )
    embed.add_field(name="1. تحديد السيرفر", value="`!set_guild [رقم] [ID]`", inline=False)
    embed.add_field(name="2. تحديد الروم الصوتي", value="`!set_channel [رقم] [ID]`", inline=False)
    embed.add_field(name="3. تحديد وقت التشغيل", value="`!set_time [رقم] [بداية] [نهاية]`\nمثال: `!set_time 1 01:00 12:00`", inline=False)
    
    await ctx.author.send(embed=embed)

@bot.command(name='set_guild')
@is_authorized()
async def set_guild(ctx, acc_id: int, guild_id: str):
    """تحديد سيرفر للحساب"""
    account = get_account(acc_id)
    
    if not account:
        return await ctx.author.send("❌ الحساب غير موجود!")
    
    _, token, _, channel_id, sh, sm, eh, em, _, _, _, _, _ = account
    update_account(acc_id, guild_id, channel_id, sh, sm, eh, em)
    await ctx.author.send(f"✅ تم تحديد السيرفر للحساب #{acc_id}")

@bot.command(name='set_channel')
@is_authorized()
async def set_channel(ctx, acc_id: int, channel_id: str):
    """تحديد الروم الصوتي"""
    account = get_account(acc_id)
    
    if not account:
        return await ctx.author.send("❌ الحساب غير موجود!")
    
    _, token, guild_id, _, sh, sm, eh, em, _, _, _, _, _ = account
    update_account(acc_id, guild_id, channel_id, sh, sm, eh, em)
    await ctx.author.send(f"✅ تم تحديد الروم الصوتي للحساب #{acc_id}")

@bot.command(name='set_time')
@is_authorized()
async def set_time(ctx, acc_id: int, start: str, end: str):
    """تحديد وقت التشغيل (مثال: 01:00 12:00)"""
    try:
        sh, sm = map(int, start.split(':'))
        eh, em = map(int, end.split(':'))
    except:
        return await ctx.author.send("❌ صيغة الوقت غير صحيحة! استخدم HH:MM")
    
    account = get_account(acc_id)
    
    if not account:
        return await ctx.author.send("❌ الحساب غير موجود!")
    
    _, token, guild_id, channel_id, _, _, _, _, _, _, _, _, _ = account
    update_account(acc_id, guild_id, channel_id, sh, sm, eh, em)
    await ctx.author.send(f"✅ تم تحديد وقت التشغيل للحساب #{acc_id}: {start} - {end}")

@bot.command(name='start')
@is_authorized()
async def start_account_cmd(ctx, acc_id: int):
    """تشغيل حساب معين"""
    account = get_account(acc_id)
    
    if not account:
        return await ctx.author.send("❌ الحساب غير موجود!")
    
    _, token, guild_id, channel_id, sh, sm, eh, em, _, _, _, _, _ = account
    
    if not guild_id or not channel_id:
        return await ctx.author.send("❌ يرجى تحديد السيرفر والروم أولاً باستخدام أوامر !setup")
    
    success = await account_manager.start_account(acc_id, token, guild_id, channel_id)
    
    if success:
        await ctx.author.send(f"✅ تم تشغيل الحساب #{acc_id}")
    else:
        await ctx.author.send(f"❌ فشل تشغيل الحساب #{acc_id}")

@bot.command(name='stop')
@is_authorized()
async def stop_account_cmd(ctx, acc_id: int):
    """إيقاف حساب معين"""
    success = await account_manager.stop_account(acc_id)
    
    if success:
        await ctx.author.send(f"✅ تم إيقاف الحساب #{acc_id}")
    else:
        await ctx.author.send(f"❌ الحساب #{acc_id} ليس قيد التشغيل")

@bot.command(name='stopall')
@is_authorized()
async def stop_all_accounts(ctx):
    """إيقاف كل الحسابات"""
    await account_manager.stop_all()
    await ctx.author.send("✅ تم إيقاف كل الحسابات")

@bot.command(name='remove')
@is_authorized()
async def remove_account_cmd(ctx, acc_id: int):
    """حذف حساب"""
    # إيقاف الحساب إذا كان شغال
    await account_manager.stop_account(acc_id)
    delete_account(acc_id)
    await ctx.author.send(f"✅ تم حذف الحساب #{acc_id}")

# ==================== إدارة الصلاحيات ====================
@bot.command(name='perms')
@is_authorized()
async def perms_menu(ctx):
    """قائمة إدارة الصلاحيات"""
    embed = discord.Embed(
        title="👑 إدارة الصلاحيات",
        color=discord.Color.gold()
    )
    embed.add_field(name="إضافة صلاحية", value="`!addperm [user_id]`", inline=False)
    embed.add_field(name="إزالة صلاحية", value="`!removeperm [user_id]`", inline=False)
    embed.add_field(name="عرض الصلاحيات", value="`!listperms`", inline=False)
    
    await ctx.author.send(embed=embed)

@bot.command(name='addperm')
@is_authorized()
async def add_permission_cmd(ctx, user_id: str):
    """إضافة شخص للتحكم"""
    if user_id == str(OWNER_ID):
        return await ctx.author.send("❌ المالك لديه الصلاحية أصلاً!")
    
    add_permission(user_id, ctx.author.id)
    await ctx.author.send(f"✅ تم إضافة <@{user_id}> إلى قائمة التحكم")

@bot.command(name='removeperm')
@is_authorized()
async def remove_permission_cmd(ctx, user_id: str):
    """إزالة شخص من التحكم"""
    if user_id == str(OWNER_ID):
        return await ctx.author.send("❌ لا يمكن إزالة المالك!")
    
    if remove_permission(user_id):
        await ctx.author.send(f"✅ تم إزالة <@{user_id}> من قائمة التحكم")
    else:
        await ctx.author.send("❌ المستخدم غير موجود في القائمة")

@bot.command(name='listperms')
@is_authorized()
async def list_permissions(ctx):
    """عرض قائمة المسموح لهم"""
    perms = get_all_permissions()
    
    if not perms:
        return await ctx.author.send("📭 لا يوجد أشخاص في القائمة")
    
    users_list = []
    for (user_id,) in perms:
        users_list.append(f"• <@{user_id}>")
    
    embed = discord.Embed(
        title="👑 قائمة المسموح لهم بالتحكم",
        description="\n".join(users_list),
        color=discord.Color.green()
    )
    await ctx.author.send(embed=embed)

# ==================== أوامر المساعدة ====================
@bot.command(name='help')
async def help_cmd(ctx):
    """عرض المساعدة"""
    embed = discord.Embed(
        title="❓ المساعدة - أوامر التحكم",
        description="الأوامر المتاحة:",
        color=discord.Color.purple()
    )
    embed.add_field(name="📋 القائمة الرئيسية", value="`!config`", inline=True)
    embed.add_field(name="📋 عرض الحسابات", value="`!list`", inline=True)
    embed.add_field(name="➕ إضافة حساب", value="`!add [token] [guild_id?] [channel_id?]`", inline=False)
    embed.add_field(name="⚙️ إعدادات حساب", value="`!setup [رقم]`", inline=True)
    embed.add_field(name="▶️ تشغيل حساب", value="`!start [رقم]`", inline=True)
    embed.add_field(name="⏹️ إيقاف حساب", value="`!stop [رقم]`", inline=True)
    embed.add_field(name="🗑️ حذف حساب", value="`!remove [رقم]`", inline=True)
    embed.add_field(name="👑 إدارة الصلاحيات", value="`!perms`", inline=True)
    
    await ctx.author.send(embed=embed)

# ==================== تشغيل البوت ====================
if __name__ == "__main__":
    init_db()
    
    if not TOKEN:
        print("❌ خطأ: لم يتم تعيين DISCORD_TOKEN في متغيرات البيئة!")
        exit(1)
    
    bot.run(TOKEN)