import asyncio
import datetime
import json
import os
import time
import traceback
from collections import defaultdict

import discord
from discord import app_commands
from discord.ext import commands

# =========================================================
# НАСТРОЙКА ИНТЕНТОВ И БОТА
# =========================================================

intents = discord.Intents.default()
intents.message_content = True
intents.members = True

bot = commands.Bot(command_prefix='!', intents=intents, help_command=None)

# =========================================================
# ФАЙЛЫ ДАННЫХ
# =========================================================

CONFIG_FILE = 'log_config.json'
KICK_COUNTER_FILE = 'kick_counts.json'
WARNINGS_FILE = 'warnings.json'
PRESET_ROLES_FILE = 'roles_preset.json'
RESULTS_CONFIG_FILE = 'results_config.json'
NICK_CONFIG_FILE = 'nick_config.json'
LINES_FILE = 'line_list.json'
ACTIVE_CHECKS_FILE = 'active_checks.json'
BACKUPS_FILE = 'backups.json'


def load_json(path: str):
    if os.path.exists(path):
        try:
            with open(path, 'r', encoding='utf-8') as f:
                return json.load(f)
        except Exception:
            return {}
    return {}


def save_json(path: str, data):
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=4)


log_config = load_json(CONFIG_FILE)
kick_counts = load_json(KICK_COUNTER_FILE)
warnings_data = load_json(WARNINGS_FILE)
preset_roles_data = load_json(PRESET_ROLES_FILE)
results_config = load_json(RESULTS_CONFIG_FILE)
nick_config = load_json(NICK_CONFIG_FILE)
lines_data = load_json(LINES_FILE)
active_checks = load_json(ACTIVE_CHECKS_FILE)
backups_db = load_json(BACKUPS_FILE)

# Анти-нюк
anti_nuke_history = defaultdict(list)
ANTI_NUKE_LIMIT = 3
ANTI_NUKE_WINDOW = 60

# =========================================================
# ВСПОМОГАТЕЛЬНЫЕ ФУНКЦИИ
# =========================================================

def build_embed(
    title: str,
    color: discord.Color,
    guild: discord.Guild,
    target: discord.abc.User | discord.Member | None = None,
    moderator: discord.abc.User | None = None,
    reason: str = 'Не указана',
    extra_fields: list[tuple[str, str, bool]] | None = None,
    thumbnail_url: str | None = None,
    description: str | None = None
) -> discord.Embed:
    embed = discord.Embed(
        title=title,
        description=description,
        color=color,
        timestamp=datetime.datetime.now(datetime.timezone.utc)
    )
    if bot.user:
        embed.set_author(
            name='Sonic Terrible • Модерация',
            icon_url=bot.user.display_avatar.url
        )
    footer_icon = guild.icon.url if guild and guild.icon else None
    embed.set_footer(text=f'{guild.name if guild else "Сервер"} • ST Guardian', icon_url=footer_icon)

    if moderator:
        embed.add_field(
            name='🛡️ Модератор',
            value=f'{moderator.mention}\n`{moderator.id}`',
            inline=True
        )
    if target:
        embed.add_field(
            name='👤 Участник',
            value=f'{target.mention}\n`{target.id}`',
            inline=True
        )
    embed.add_field(name='📝 Причина', value=f'```{reason[:1000]}```', inline=False)

    if extra_fields:
        for name, value, inline in extra_fields:
            embed.add_field(name=name, value=value, inline=inline)

    if thumbnail_url:
        embed.set_thumbnail(url=thumbnail_url)
    elif target and getattr(target, 'display_avatar', None):
        embed.set_thumbnail(url=target.display_avatar.url)

    return embed


async def send_log(guild: discord.Guild, embed: discord.Embed):
    if guild is None:
        return
    channel_id = log_config.get(str(guild.id))
    if not channel_id:
        return
    channel = guild.get_channel(int(channel_id))
    if channel is None:
        try:
            channel = await guild.fetch_channel(int(channel_id))
        except Exception:
            return
    try:
        await channel.send(embed=embed)
    except Exception as e:
        print(f'Не удалось отправить лог: {e}')


async def check_anti_nuke(guild: discord.Guild, moderator: discord.User, action_name: str):
    now = time.time()
    history = anti_nuke_history[moderator.id]
    history[:] = [t for t in history if now - t <= ANTI_NUKE_WINDOW]
    history.append(now)

    if len(history) > ANTI_NUKE_LIMIT:
        embed = build_embed(
            title='🚨 ТРЕВОГА: АНТИ-НЮК СИСТЕМА',
            color=discord.Color.brand_red(),
            guild=guild,
            moderator=moderator,
            reason='Слишком много карательных действий за короткое время!',
            extra_fields=[
                ('⚠️ Действие', f'`{action_name}`', True),
                ('📊 Действий за 60 сек', f'`{len(history)} / {ANTI_NUKE_LIMIT}`', True)
            ],
            description='Обнаружена подозрительная активность модератора. Проверьте аккаунт!'
        )
        await send_log(guild, embed)
        history.clear()


def get_kick_key(guild_id: int, user_id: int) -> str:
    return f'{guild_id}:{user_id}'


def get_warns(guild_id: int, user_id: int) -> list:
    return warnings_data.get(f'{guild_id}:{user_id}', [])


def set_warns(guild_id: int, user_id: int, warns: list):
    key = f'{guild_id}:{user_id}'
    if warns:
        warnings_data[key] = warns
    elif key in warnings_data:
        del warnings_data[key]
    save_json(WARNINGS_FILE, warnings_data)


async def apply_warn_to_member(guild: discord.Guild, member: discord.Member, moderator: discord.abc.User, reason: str):
    warns = get_warns(guild.id, member.id)
    new_id = max((w.get('id', 0) for w in warns), default=0) + 1
    warns.append({
        'id': new_id,
        'reason': reason,
        'moderator_id': moderator.id,
        'moderator_name': str(moderator),
        'timestamp': int(time.time())
    })
    set_warns(guild.id, member.id, warns)
    total = len(warns)

    try:
        dm_embed = discord.Embed(
            title=f'⚠️ Вам выдано предупреждение на сервере {guild.name}',
            description='Пожалуйста, ознакомьтесь с причиной и соблюдайте правила сервера.',
            color=discord.Color.yellow(),
            timestamp=datetime.datetime.now(datetime.timezone.utc)
        )
        if guild.icon:
            dm_embed.set_thumbnail(url=guild.icon.url)
        dm_embed.add_field(name='📝 Причина', value=f'```{reason[:1000]}```', inline=False)
        dm_embed.add_field(name='🛡️ Модератор', value=str(moderator), inline=True)
        dm_embed.add_field(name='🔢 Номер варна', value=f'`#{new_id}`', inline=True)
        dm_embed.add_field(name='📊 Всего предупреждений', value=f'`{total}/3`', inline=True)
        if total >= 3:
            dm_embed.add_field(
                name='🚨 Внимание',
                value='У вас достигнут лимит предупреждений (3/3). Возможен бан или длительный тайм-аут!',
                inline=False
            )
        dm_embed.set_footer(text=f'{guild.name} • ST Guardian')
        await member.send(embed=dm_embed)
    except Exception as e:
        print(f'[Warn] Не удалось отправить ЛС {member}: {e}')

    return new_id, total


# =========================================================
# ЗАПУСК И СИНХРОНИЗАЦИЯ
# =========================================================

@bot.event
async def on_ready():
    if not getattr(bot, '_active_check_views_restored', False):
        for check_id, check in active_checks.items():
            if check.get('finished') and not check.get('ignored') and check.get('result_message_id'):
                try:
                    bot.add_view(ActiveResultView(str(check_id)))
                except Exception as e:
                    print(f'[ActiveCheck] Не удалось восстановить view {check_id}: {e}')
        bot._active_check_views_restored = True

    for guild in bot.guilds:
        try:
            bot.tree.copy_global_to(guild=guild)
            await bot.tree.sync(guild=guild)
            print(f'Команды обновлены на сервере: {guild.name}')
        except Exception as e:
            print(f'Ошибка синхронизации: {e}')

    print(f'Бот {bot.user} успешно запущен!')


# =========================================================
# ЛОГИ ВХОДА/ВЫХОДА
# =========================================================

@bot.event
async def on_member_join(member: discord.Member):
    embed = build_embed(
        title='📥 Участник зашёл на сервер',
        color=discord.Color.emerald(),
        guild=member.guild,
        target=member,
        reason='—',
        extra_fields=[
            ('📅 Аккаунт создан', discord.utils.format_dt(member.created_at, 'R'), True),
            ('👥 Участников сейчас', str(member.guild.member_count), True)
        ],
        description=f'Добро пожаловать, {member.mention}!'
    )
    await send_log(member.guild, embed)


@bot.event
async def on_member_remove(member: discord.Member):
    embed = build_embed(
        title='📤 Участник покинул сервер',
        color=discord.Color.dark_red(),
        guild=member.guild,
        target=member,
        reason='—',
        extra_fields=[
            ('📅 Был на сервере с', discord.utils.format_dt(member.joined_at, 'R') if member.joined_at else 'Неизвестно', True)
        ]
    )
    await send_log(member.guild, embed)


# =========================================================
# НАСТРОЙКА ЛОГОВ
# =========================================================

@bot.tree.command(name='set_logs', description='Назначить канал для логов модерации')
@app_commands.default_permissions(manage_guild=True)
@app_commands.describe(channel='Канал, куда бот будет присылать логи')
async def set_logs(interaction: discord.Interaction, channel: discord.TextChannel):
    log_config[str(interaction.guild.id)] = channel.id
    save_json(CONFIG_FILE, log_config)
    await interaction.response.send_message(
        f'✅ Канал логов установлен: {channel.mention}',
        ephemeral=True
    )


@bot.tree.command(name='disable_logs', description='Отключить логи на этом сервере')
@app_commands.default_permissions(manage_guild=True)
async def disable_logs(interaction: discord.Interaction):
    if str(interaction.guild.id) in log_config:
        del log_config[str(interaction.guild.id)]
        save_json(CONFIG_FILE, log_config)
        await interaction.response.send_message('✅ Логи отключены.', ephemeral=True)
    else:
        await interaction.response.send_message('❌ Логи и так не были включены.', ephemeral=True)


# =========================================================
# УПРАВЛЕНИЕ РОЛЯМИ (до 10 ролей)
# =========================================================

async def safe_replace_roles(
    interaction: discord.Interaction,
    member: discord.Member,
    new_roles: list[discord.Role],
    reason: str
) -> tuple[bool, str]:
    guild = interaction.guild
    me = guild.me

    if member.id == guild.owner_id:
        return False, '❌ Нельзя менять роли владельцу сервера.'
    if member.id == me.id:
        return False, '❌ Нельзя менять роли самому боту.'
    if member.top_role >= me.top_role:
        return False, '❌ Роль участника выше или равна роли бота. Подними роль бота выше.'

    unremovable = [
        r for r in member.roles
        if not r.is_default() and (r.managed or r >= me.top_role)
    ]
    if unremovable:
        names = ', '.join(r.name for r in unremovable)
        return False, f'❌ Бот не может снять эти роли (управляемые или выше роли бота): **{names}**'

    valid_new = []
    skipped = []
    seen_ids = set()
    for r in new_roles:
        if r.id in seen_ids:
            continue
        seen_ids.add(r.id)
        if r.is_default() or r.managed:
            continue
        if r >= me.top_role:
            skipped.append(r.name)
            continue
        valid_new.append(r)

    try:
        await member.edit(roles=valid_new, reason=reason)
    except discord.Forbidden:
        return False, '❌ Не хватает прав (нужно право «Управлять ролями» и роль бота выше ролей).'
    except Exception as e:
        return False, f'❌ Ошибка: {e}'

    msg = '✅ Роли обновлены.'
    if skipped:
        msg += f'\n⚠️ Пропущены (выше роли бота): {", ".join(skipped)}'
    return True, msg


@bot.tree.command(name='set_preset_roles', description='Сохранить шаблон ролей (до 10 штук) для /apply_preset')
@app_commands.default_permissions(manage_roles=True)
@app_commands.describe(
    role1='Роль 1',
    role2='Роль 2 (необязательно)',
    role3='Роль 3 (необязательно)',
    role4='Роль 4 (необязательно)',
    role5='Роль 5 (необязательно)',
    role6='Роль 6 (необязательно)',
    role7='Роль 7 (необязательно)',
    role8='Роль 8 (необязательно)',
    role9='Роль 9 (необязательно)',
    role10='Роль 10 (необязательно)'
)
async def set_preset_roles(
    interaction: discord.Interaction,
    role1: discord.Role,
    role2: discord.Role | None = None,
    role3: discord.Role | None = None,
    role4: discord.Role | None = None,
    role5: discord.Role | None = None,
    role6: discord.Role | None = None,
    role7: discord.Role | None = None,
    role8: discord.Role | None = None,
    role9: discord.Role | None = None,
    role10: discord.Role | None = None
):
    raw_roles = [role1, role2, role3, role4, role5, role6, role7, role8, role9, role10]
    roles = []
    seen = set()
    for r in raw_roles:
        if r is not None and r.id not in seen:
            seen.add(r.id)
            roles.append(r)

    preset_roles_data[str(interaction.guild.id)] = [r.id for r in roles]
    save_json(PRESET_ROLES_FILE, preset_roles_data)

    embed = discord.Embed(
        title='✅ Шаблон ролей сохранён',
        description='\n'.join(f'• {r.mention}' for r in roles),
        color=discord.Color.green()
    )
    embed.set_footer(text=f'Ролей в шаблоне: {len(roles)}/10 • Применить: /apply_preset')
    await interaction.response.send_message(embed=embed, ephemeral=True)


@bot.tree.command(name='apply_preset', description='Снять все роли и выдать сохранённый шаблон ролей')
@app_commands.default_permissions(manage_roles=True)
@app_commands.describe(member='Кому применить шаблон', reason='Причина')
async def apply_preset(
    interaction: discord.Interaction,
    member: discord.Member,
    reason: str = 'Применение шаблона ролей'
):
    await interaction.response.defer(ephemeral=True)
    guild_id = str(interaction.guild.id)
    role_ids = preset_roles_data.get(guild_id)

    if not role_ids:
        await interaction.followup.send(
            '❌ Шаблон ролей ещё не настроен. Сначала вызови `/set_preset_roles`.',
            ephemeral=True
        )
        return

    roles = [interaction.guild.get_role(rid) for rid in role_ids]
    roles = [r for r in roles if r is not None]

    ok, msg = await safe_replace_roles(interaction, member, roles, reason)
    if ok:
        log_embed = build_embed(
            title='🏷️ Применён шаблон ролей',
            color=discord.Color.blurple(),
            guild=interaction.guild,
            target=member,
            moderator=interaction.user,
            reason=reason,
            extra_fields=[
                ('📋 Новые роли', ', '.join(r.mention for r in roles) or '`Нет`', False)
            ]
        )
        await send_log(interaction.guild, log_embed)

    await interaction.followup.send(msg, ephemeral=True)


@bot.tree.command(name='set_roles', description='Снять все роли и выдать указанные роли (до 10 штук)')
@app_commands.default_permissions(manage_roles=True)
@app_commands.describe(
    member='Кому выдать роли',
    role1='Роль 1',
    role2='Роль 2 (необязательно)',
    role3='Роль 3 (необязательно)',
    role4='Роль 4 (необязательно)',
    role5='Роль 5 (необязательно)',
    role6='Роль 6 (необязательно)',
    role7='Роль 7 (необязательно)',
    role8='Роль 8 (необязательно)',
    role9='Роль 9 (необязательно)',
    role10='Роль 10 (необязательно)',
    reason='Причина'
)
async def set_roles(
    interaction: discord.Interaction,
    member: discord.Member,
    role1: discord.Role,
    role2: discord.Role | None = None,
    role3: discord.Role | None = None,
    role4: discord.Role | None = None,
    role5: discord.Role | None = None,
    role6: discord.Role | None = None,
    role7: discord.Role | None = None,
    role8: discord.Role | None = None,
    role9: discord.Role | None = None,
    role10: discord.Role | None = None,
    reason: str = 'Изменение ролей'
):
    await interaction.response.defer(ephemeral=True)
    raw_roles = [role1, role2, role3, role4, role5, role6, role7, role8, role9, role10]
    roles = []
    seen = set()
    for r in raw_roles:
        if r is not None and r.id not in seen:
            seen.add(r.id)
            roles.append(r)

    ok, msg = await safe_replace_roles(interaction, member, roles, reason)
    if ok:
        log_embed = build_embed(
            title='🏷️ Роли участника заменены',
            color=discord.Color.blurple(),
            guild=interaction.guild,
            target=member,
            moderator=interaction.user,
            reason=reason,
            extra_fields=[
                ('📋 Новые роли', ', '.join(r.mention for r in roles), False)
            ]
        )
        await send_log(interaction.guild, log_embed)

    await interaction.followup.send(msg, ephemeral=True)


@bot.tree.command(name='clear_roles', description='Снять все роли с участника')
@app_commands.default_permissions(manage_roles=True)
@app_commands.describe(member='У кого очистить роли', reason='Причина')
async def clear_roles(
    interaction: discord.Interaction,
    member: discord.Member,
    reason: str = 'Очистка ролей'
):
    await interaction.response.defer(ephemeral=True)
    ok, msg = await safe_replace_roles(interaction, member, [], reason)
    if ok:
        log_embed = build_embed(
            title='🧹 Все роли сняты',
            color=discord.Color.dark_orange(),
            guild=interaction.guild,
            target=member,
            moderator=interaction.user,
            reason=reason,
            extra_fields=[
                ('📋 Статус', '`Все снимаемые роли удалены`', True)
            ]
        )
        await send_log(interaction.guild, log_embed)

    await interaction.followup.send(msg, ephemeral=True)


# =========================================================
# СИСТЕМА НИКОВ (приписка + сохранение оригинала + массовый сброс)
# =========================================================

OLD_PREFIXES = [
    '⚡ ST • @',
    '⚡ ST • ',
    '⚡ ST •',
    '⚡ ST | ',
    '⚡ ST |',
    'ST | ',
    'ST |',
    'ꜱᴛ • ',
    'ꜱᴛ •',
    '✦ ST ⇝ ',
    '✦ ST ⇝',
    '[ST] ',
    '[ST]',
    '⚡ ',
]


def strip_existing_prefix(raw: str, current_prefix: str) -> str:
    if not raw:
        return ''
    prefixes = [p for p in ([current_prefix] + OLD_PREFIXES) if p]
    for p in sorted(set(prefixes), key=len, reverse=True):
        if raw.startswith(p):
            return raw[len(p):]
        p_no_space = p.rstrip()
        if p_no_space and raw.startswith(p_no_space):
            return raw[len(p_no_space):]
    return raw


def get_saved_base(guild_id: int, user_id: int) -> str | None:
    bases = nick_config.get('_bases') or {}
    return bases.get(f'{guild_id}:{user_id}')


def save_base_name(guild_id: int, user_id: int, base: str | None):
    bases = nick_config.setdefault('_bases', {})
    key = f'{guild_id}:{user_id}'
    if base:
        bases[key] = base
    else:
        bases.pop(key, None)
    save_json(NICK_CONFIG_FILE, nick_config)


def get_true_base(member: discord.Member, prefix: str) -> str:
    saved = get_saved_base(member.guild.id, member.id)
    raw_nick = member.nick

    if raw_nick:
        stripped = strip_existing_prefix(raw_nick, prefix).strip()
        if saved and stripped in (member.name, member.global_name):
            return saved
        if stripped:
            return stripped

    if saved:
        return saved
    return member.global_name or member.name


def build_prefixed_nick(cfg: dict, member: discord.Member, forced_base: str | None = None) -> tuple[str, str]:
    prefix = cfg.get('prefix', '⚡ ST • ')
    if forced_base is not None:
        base = forced_base.strip()
    else:
        base = get_true_base(member, prefix).strip()

    max_base = max(1, 32 - len(prefix))
    return f'{prefix}{base[:max_base]}', base


async def apply_nick_for_member(
    guild: discord.Guild,
    member: discord.Member,
    reason: str = 'Nickname Prefix',
    forced_base: str | None = None
):
    cfg = nick_config.get(str(guild.id))
    if not cfg or 'prefix' not in cfg:
        return False, '❌ Система ников не настроена. Вызови `/nick_setup`.'

    me = guild.me
    if member.id == guild.owner_id:
        return False, '❌ Владельцу сервера ник не меняется.'
    if member.id == me.id:
        return False, '❌ Боту ник не меняется.'
    if member.top_role >= me.top_role:
        return False, '❌ Роль участника выше или равна роли бота.'
    if not me.guild_permissions.manage_nicknames:
        return False, '❌ У бота нет права «Управлять никнеймами».'

    new_nick, base = build_prefixed_nick(cfg, member, forced_base=forced_base)
    save_base_name(guild.id, member.id, base)

    if member.nick == new_nick:
        return False, f'ℹ️ У {member.mention} уже стоит нужный ник: `{new_nick}`'

    try:
        await member.edit(nick=new_nick, reason=reason)
        return True, f'✅ Ник {member.mention} изменён на `{new_nick}`'
    except discord.Forbidden:
        return False, f'❌ Нет прав сменить ник {member.mention}.'
    except Exception as e:
        return False, f'❌ Ошибка для {member.mention}: {e}'


@bot.tree.command(name='nick_setup', description='Настроить приписку в начале ника (только админы)')
@app_commands.default_permissions(manage_guild=True)
@app_commands.describe(
    role='Роль, при выдаче которой бот ставит приписку',
    style='Готовый стиль приписки',
    custom_prefix='Своя приписка (если выбран стиль «Свой вариант»)',
    auto_apply='Автоматически менять ник при выдаче роли'
)
@app_commands.choices(style=[
    app_commands.Choice(name='⚡ ST • Ник', value='preset_1'),
    app_commands.Choice(name='⚡ ST | Ник', value='preset_2'),
    app_commands.Choice(name='ST | Ник', value='preset_3'),
    app_commands.Choice(name='✦ ST ⇝ Ник', value='preset_4'),
    app_commands.Choice(name='[ST] Ник', value='preset_5'),
    app_commands.Choice(name='Свой вариант', value='custom'),
])
async def nick_setup_cmd(
    interaction: discord.Interaction,
    role: discord.Role,
    style: app_commands.Choice[str],
    custom_prefix: str = '',
    auto_apply: bool = True
):
    presets = {
        'preset_1': '⚡ ST • ',
        'preset_2': '⚡ ST | ',
        'preset_3': 'ST | ',
        'preset_4': '✦ ST ⇝ ',
        'preset_5': '[ST] ',
    }

    if style.value == 'custom':
        if not custom_prefix.strip():
            await interaction.response.send_message('❌ Укажи `custom_prefix` для своего варианта.', ephemeral=True)
            return
        prefix = custom_prefix.strip() + ' '
    else:
        prefix = presets[style.value]

    if len(prefix) >= 31:
        await interaction.response.send_message('❌ Приписка слишком длинная.', ephemeral=True)
        return

    cfg = nick_config.setdefault(str(interaction.guild.id), {})
    cfg['role_id'] = role.id
    cfg['prefix'] = prefix
    cfg['auto_apply'] = auto_apply
    save_json(NICK_CONFIG_FILE, nick_config)

    base = get_true_base(interaction.user, prefix)
    example = (prefix + base)[:32]

    embed = discord.Embed(
        title='✅ Приписка настроена',
        description=(
            f'**Роль:** {role.mention}\n'
            f'**Приписка:** `{prefix}`\n'
            f'**Авто-смена:** `{"вкл" if auto_apply else "выкл"}`\n'
            f'**Пример:** `{example}`'
        ),
        color=discord.Color.green()
    )
    await interaction.response.send_message(embed=embed, ephemeral=True)


@bot.tree.command(name='nick_config', description='Показать текущую настройку приписки')
@app_commands.default_permissions(manage_guild=True)
async def nick_config_cmd(interaction: discord.Interaction):
    cfg = nick_config.get(str(interaction.guild.id))
    if not cfg or 'prefix' not in cfg:
        await interaction.response.send_message('❌ Приписка ещё не настроена. Используй `/nick_setup`.', ephemeral=True)
        return

    role = interaction.guild.get_role(int(cfg['role_id']))
    embed = discord.Embed(title='⚙️ Настройки приписки ников', color=discord.Color.blurple())
    embed.add_field(name='Роль', value=role.mention if role else f"`{cfg['role_id']}` (удалена)", inline=True)
    embed.add_field(name='Приписка', value=f"`{cfg.get('prefix', '')}`", inline=True)
    embed.add_field(name='Авто-смена', value='✅ Вкл' if cfg.get('auto_apply', True) else '❌ Выкл', inline=True)
    await interaction.response.send_message(embed=embed, ephemeral=True)


@bot.tree.command(name='nick_apply', description='Поставить приписку одному участнику')
@app_commands.default_permissions(manage_nicknames=True)
@app_commands.describe(
    member='Кому поставить приписку',
    base_name='Точный ник без приписки (если нужно задать вручную)'
)
async def nick_apply_cmd(
    interaction: discord.Interaction,
    member: discord.Member,
    base_name: str | None = None
):
    await interaction.response.defer(ephemeral=True)
    ok, msg = await apply_nick_for_member(interaction.guild, member, reason='Manual nickname apply', forced_base=base_name)
    await interaction.followup.send(msg, ephemeral=True)


@bot.tree.command(name='nick_reset', description='Сбросить ник участнику')
@app_commands.default_permissions(manage_nicknames=True)
@app_commands.describe(
    member='Кому сбросить ник',
    whole_nick='True — стереть весь серверный ник; False — убрать только приписку'
)
async def nick_reset_cmd(interaction: discord.Interaction, member: discord.Member, whole_nick: bool = False):
    await interaction.response.defer(ephemeral=True)
    me = interaction.guild.me
    if member.id == interaction.guild.owner_id:
        await interaction.followup.send('❌ Владельцу сервера ник не сбрасывается.', ephemeral=True)
        return
    if member.top_role >= me.top_role:
        await interaction.followup.send('❌ Роль участника выше или равна роли бота.', ephemeral=True)
        return

    try:
        if whole_nick:
            await member.edit(nick=None, reason='Full nickname reset')
            save_base_name(interaction.guild.id, member.id, None)
            await interaction.followup.send(f'✅ Серверный ник {member.mention} полностью сброшен.', ephemeral=True)
        else:
            cfg = nick_config.get(str(interaction.guild.id)) or {}
            prefix = cfg.get('prefix', '')
            base = get_true_base(member, prefix)
            await member.edit(nick=base, reason='Prefix only reset')
            await interaction.followup.send(f'✅ Приписка снята. Ник теперь: `{base}`', ephemeral=True)
    except discord.Forbidden:
        await interaction.followup.send('❌ Не хватает прав.', ephemeral=True)
    except Exception as e:
        await interaction.followup.send(f'❌ Ошибка: {e}', ephemeral=True)


@bot.tree.command(name='nick_sync', description='Поставить приписку всем с ролью из настроек')
@app_commands.default_permissions(manage_nicknames=True)
async def nick_sync_cmd(interaction: discord.Interaction):
    await interaction.response.defer(ephemeral=True)
    cfg = nick_config.get(str(interaction.guild.id))
    if not cfg or 'role_id' not in cfg:
        await interaction.followup.send('❌ Сначала `/nick_setup`.', ephemeral=True)
        return

    role = interaction.guild.get_role(int(cfg['role_id']))
    if not role:
        await interaction.followup.send('❌ Роль не найдена.', ephemeral=True)
        return

    targets = [m for m in role.members if not m.bot]
    ok_count = skip_count = fail_count = 0

    for m in targets:
        ok, msg = await apply_nick_for_member(interaction.guild, m, reason='Nickname Sync')
        if ok:
            ok_count += 1
        elif 'уже стоит' in msg:
            skip_count += 1
        else:
            fail_count += 1
        await asyncio.sleep(1.2)

    embed = discord.Embed(
        title='🔄 Синхронизация завершена',
        description=f'✅ Изменено: `{ok_count}`\nℹ️ Без изменений: `{skip_count}`\n❌ Ошибок: `{fail_count}`',
        color=discord.Color.green() if fail_count == 0 else discord.Color.orange()
    )
    await interaction.followup.send(embed=embed, ephemeral=True)


@bot.event
async def on_member_update(before: discord.Member, after: discord.Member):
    if after.guild is None or after.bot:
        return
    cfg = nick_config.get(str(after.guild.id))
    if not cfg or 'role_id' not in cfg or not cfg.get('auto_apply', True):
        return
    role_id = int(cfg['role_id'])
    if role_id in {r.id for r in after.roles} and role_id not in {r.id for r in before.roles}:
        expected, _ = build_prefixed_nick(cfg, after)
        if after.nick != expected:
            await apply_nick_for_member(after.guild, after, reason='Auto clan nickname')


class ResetAllConfirmView(discord.ui.View):
    def __init__(self, guild: discord.Guild, members: list[discord.Member], whole_nick: bool = True):
        super().__init__(timeout=60)
        self.guild = guild
        self.members = members
        self.whole_nick = whole_nick

    @discord.ui.button(label='Подтвердить сброс', emoji='✅', style=discord.ButtonStyle.danger)
    async def confirm(self, interaction: discord.Interaction, button: discord.ui.Button):
        for item in self.children:
            item.disabled = True
        await interaction.response.edit_message(content='🔄 Запущен массовый сброс ников в фоне. Это может занять время.', view=self)

        async def worker():
            ok = fail = 0
            for m in self.members:
                if m.id == self.guild.owner_id or m.bot:
                    continue
                if m.top_role >= self.guild.me.top_role:
                    fail += 1
                    continue

                try:
                    if self.whole_nick:
                        await m.edit(nick=None, reason='Mass full nickname reset')
                        save_base_name(self.guild.id, m.id, None)
                    else:
                        cfg = nick_config.get(str(self.guild.id)) or {}
                        prefix = cfg.get('prefix', '')
                        base = get_true_base(m, prefix)
                        await m.edit(nick=base, reason='Mass prefix reset')
                    ok += 1
                except discord.HTTPException as e:
                    if e.status == 429:
                        retry_after = getattr(e, 'retry_after', 60)
                        print(f'[NickResetAll] Rate limit, ждём {retry_after} сек...')
                        await asyncio.sleep(retry_after + 1)
                        fail += 1
                    else:
                        fail += 1
                except Exception as e:
                    print(f'[NickResetAll] Ошибка для {m}: {e}')
                    fail += 1
                await asyncio.sleep(2)
            print(f'[NickResetAll] Готово: сброшено {ok}, ошибок {fail}')

        bot.loop.create_task(worker())

    @discord.ui.button(label='Отмена', emoji='❌', style=discord.ButtonStyle.gray)
    async def cancel(self, interaction: discord.Interaction, button: discord.ui.Button):
        for item in self.children:
            item.disabled = True
        await interaction.response.edit_message(content='❌ Сброс отменён.', view=self)


@bot.tree.command(name='nick_reset_all', description='Полностью сбросить серверные ники у всех (или у роли)')
@app_commands.default_permissions(manage_nicknames=True)
@app_commands.describe(
    role='Сбросить только у участников с этой ролью (необязательно)',
    whole_nick='True — стереть весь ник; False — убрать только приписку'
)
async def nick_reset_all_cmd(
    interaction: discord.Interaction,
    role: discord.Role | None = None,
    whole_nick: bool = True
):
    await interaction.response.defer(ephemeral=True)

    members = role.members if role else interaction.guild.members
    targets = [m for m in members if not m.bot and m.id != interaction.guild.owner_id]

    if not targets:
        await interaction.followup.send('ℹ️ Нет участников для сброса.', ephemeral=True)
        return

    embed = discord.Embed(
        title='⚠️ Подтверждение массового сброса ников',
        description=(
            f'Будет затронуто участников: **{len(targets)}**\n'
            f'Режим: `{"Полный сброс серверного ника" if whole_nick else "Снятие только приписки"}`'
        ),
        color=discord.Color.red()
    )
    await interaction.followup.send(
        embed=embed,
        view=ResetAllConfirmView(interaction.guild, targets, whole_nick=whole_nick),
        ephemeral=True
    )


# =========================================================
# ОПОВЕЩЕНИЯ (/announce) И РЕЙДЫ (/raid)
# =========================================================

class AnnounceConfirmView(discord.ui.View):
    def __init__(self, author: discord.Member, text: str, ping_type: str, role: discord.Role | None):
        super().__init__(timeout=60)
        self.author = author
        self.text = text
        self.ping_type = ping_type
        self.role = role

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.author.id:
            await interaction.response.send_message(
                '❌ Это подтверждение может нажать только автор команды.',
                ephemeral=True
            )
            return False
        return True

    @discord.ui.button(label='Подтвердить', emoji='✅', style=discord.ButtonStyle.green)
    async def confirm(self, interaction: discord.Interaction, button: discord.ui.Button):
        for child in self.children:
            child.disabled = True
        await interaction.response.edit_message(content='✅ Оповещение отправлено!', view=self)

        if self.ping_type == 'everyone':
            content = f'@everyone\n{self.text}'
            allowed = discord.AllowedMentions(everyone=True)
        elif self.ping_type == 'here':
            content = f'@here\n{self.text}'
            allowed = discord.AllowedMentions(everyone=True)
        elif self.ping_type == 'role' and self.role:
            content = f'{self.role.mention}\n{self.text}'
            allowed = discord.AllowedMentions(roles=True)
        else:
            content = self.text
            allowed = discord.AllowedMentions.none()

        embed = discord.Embed(
            title='📢 Оповещение клана',
            description=self.text[:4000],
            color=discord.Color.brand_red() if self.ping_type == 'everyone' else discord.Color.orange(),
            timestamp=datetime.datetime.now(datetime.timezone.utc)
        )
        embed.set_author(
            name=f'Отправил: {interaction.user.display_name}',
            icon_url=interaction.user.display_avatar.url
        )
        if interaction.guild and interaction.guild.icon:
            embed.set_footer(text=interaction.guild.name, icon_url=interaction.guild.icon.url)

        await interaction.channel.send(content=content, embed=embed, allowed_mentions=allowed)

        log_embed = build_embed(
            title='📢 Отправлено оповещение',
            color=discord.Color.orange(),
            guild=interaction.guild,
            moderator=interaction.user,
            reason=self.text,
            extra_fields=[
                ('🔔 Тип пинга', f'`{self.ping_type}`', True),
                ('📺 Канал', interaction.channel.mention, True)
            ]
        )
        await send_log(interaction.guild, log_embed)

    @discord.ui.button(label='Отмена', emoji='❌', style=discord.ButtonStyle.red)
    async def cancel(self, interaction: discord.Interaction, button: discord.ui.Button):
        for child in self.children:
            child.disabled = True
        await interaction.response.edit_message(content='❌ Оповещение отменено.', view=self)


@bot.tree.command(name='announce', description='Отправить оповещение клану (с пингом)')
@app_commands.default_permissions(manage_guild=True)
@app_commands.describe(
    text='Текст оповещения',
    ping='Кого пинговать',
    role='Роль (если выбран пинг роли)'
)
@app_commands.choices(ping=[
    app_commands.Choice(name='Все (@everyone)', value='everyone'),
    app_commands.Choice(name='Онлайн (@here)', value='here'),
    app_commands.Choice(name='Роль', value='role'),
    app_commands.Choice(name='Без пинга', value='none')
])
async def announce(
    interaction: discord.Interaction,
    text: str,
    ping: app_commands.Choice[str],
    role: discord.Role | None = None
):
    if ping.value == 'role' and role is None:
        await interaction.response.send_message(
            '❌ Выбери роль для пинга или выбери другой тип оповещения.',
            ephemeral=True
        )
        return

    desc = (
        f'**Текст:**\n{text[:1000]}\n\n'
        f'**Пинг:** `{ping.name}`'
        + (f'\n**Роль:** {role.mention}' if role else '')
        + '\n\n⚠️ Нажми «Подтвердить», чтобы отправить.'
    )
    await interaction.response.send_message(
        content=desc,
        view=AnnounceConfirmView(interaction.user, text, ping.value, role),
        ephemeral=True
    )


class RaidView(discord.ui.View):
    def __init__(self, host: discord.Member, title: str, when_str: str, max_slots: int, note: str):
        super().__init__(timeout=None)
        self.host = host
        self.title = title
        self.when_str = when_str
        self.max_slots = max_slots
        self.note = note
        self.participants: list[discord.Member] = []
        self.reserve: list[discord.Member] = []
        self.closed = False
        self.started = False

    def build_embed(self, guild: discord.Guild) -> discord.Embed:
        color = discord.Color.dark_gray() if self.closed else discord.Color.blurple()
        embed = discord.Embed(
            title=f'⚔️ Рейд: {self.title}',
            color=color,
            timestamp=datetime.datetime.now(datetime.timezone.utc)
        )
        if bot.user:
            embed.set_author(name='Sonic Terrible • Сборы', icon_url=bot.user.display_avatar.url)
        footer_icon = guild.icon.url if guild.icon else None
        embed.set_footer(
            text=f'{guild.name} • Статус: {"Рейд начат" if self.started else ("Набор закрыт" if self.closed else "Открыт")}',
            icon_url=footer_icon
        )

        embed.add_field(name='👑 Организатор', value=self.host.mention, inline=True)
        embed.add_field(name='🕒 Время', value=self.when_str[:1000], inline=True)
        embed.add_field(
            name='👥 Слоты',
            value=f'`{len(self.participants)}/{self.max_slots}`',
            inline=True
        )

        if self.participants:
            lines = [f'`{i+1}.` {m.mention}' for i, m in enumerate(self.participants)]
            main_text = '\n'.join(lines[:50])
        else:
            main_text = 'Пока никто не записался.'
        embed.add_field(name='📋 Основной состав', value=main_text, inline=False)

        if self.reserve:
            res_lines = [f'`Р{i+1}.` {m.mention}' for i, m in enumerate(self.reserve)]
            embed.add_field(name='🪑 Резерв', value='\n'.join(res_lines[:30]), inline=False)

        embed.add_field(name='📝 Примечание', value=f'```{self.note[:1000]}```', inline=False)
        return embed

    async def update_card(self, interaction: discord.Interaction):
        await interaction.response.edit_message(
            embed=self.build_embed(interaction.guild),
            view=self
        )

    def is_host_or_admin(self, member: discord.Member) -> bool:
        return member.id == self.host.id or member.guild_permissions.manage_guild

    @discord.ui.button(label='Записаться', emoji='✅', style=discord.ButtonStyle.green)
    async def join_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        if self.closed:
            await interaction.response.send_message('🔒 Набор уже закрыт.', ephemeral=True)
            return

        user = interaction.user
        if user in self.participants or user in self.reserve:
            await interaction.response.send_message('ℹ️ Ты уже в списке!', ephemeral=True)
            return

        if len(self.participants) < self.max_slots:
            self.participants.append(user)
            msg = f'✅ Ты записан в основной состав (`{len(self.participants)}/{self.max_slots}`).'
        else:
            self.reserve.append(user)
            msg = f'🪑 Основной состав полон — ты добавлен в резерв (`#{len(self.reserve)}`).'

        await self.update_card(interaction)
        await interaction.followup.send(msg, ephemeral=True)

    @discord.ui.button(label='Выйти', emoji='❌', style=discord.ButtonStyle.red)
    async def leave_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        user = interaction.user
        if user in self.participants:
            self.participants.remove(user)
            promoted = None
            if self.reserve and not self.closed:
                promoted = self.reserve.pop(0)
                self.participants.append(promoted)
            await self.update_card(interaction)
            extra = f'\n🔼 Из резерва поднят {promoted.mention}.' if promoted else ''
            await interaction.followup.send(f'✅ Ты вышел из состава.{extra}', ephemeral=True)
        elif user in self.reserve:
            self.reserve.remove(user)
            await self.update_card(interaction)
            await interaction.followup.send('✅ Ты убран из резерва.', ephemeral=True)
        else:
            await interaction.response.send_message('❌ Тебя нет в списке.', ephemeral=True)

    @discord.ui.button(label='Начать рейд', style=discord.ButtonStyle.primary, row=1)
    async def start_raid_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not self.is_host_or_admin(interaction.user):
            await interaction.response.send_message(
                'Начать рейд может только организатор или администратор.', ephemeral=True
            )
            return
        if self.started:
            await interaction.response.send_message('Этот рейд уже отмечен как начатый.', ephemeral=True)
            return
        if not self.participants:
            await interaction.response.send_message(
                'Нельзя начать рейд: основной состав пока пуст.', ephemeral=True
            )
            return

        mentions = [member.mention for member in self.participants]
        start_embed = discord.Embed(
            title='ST RAID START',
            description=f'**{self.title}**\nВремя: {self.when_str[:300]}',
            color=discord.Color.from_rgb(46, 125, 210),
            timestamp=datetime.datetime.now(datetime.timezone.utc)
        )
        start_embed.add_field(name='ОРГАНИЗАТОР', value=self.host.mention, inline=True)
        start_embed.add_field(name='СОСТАВ', value=f'`{len(self.participants)}/{self.max_slots}`', inline=True)
        roster_lines = [f'`{i + 1}.` {member.mention}' for i, member in enumerate(self.participants)]
        for offset in range(0, len(roster_lines), 20):
            chunk = roster_lines[offset:offset + 20]
            field_name = 'УЧАСТНИКИ' if offset == 0 else 'УЧАСТНИКИ (ПРОДОЛЖЕНИЕ)'
            start_embed.add_field(name=field_name, value='\n'.join(chunk), inline=False)
        if self.note and self.note != 'Не указано':
            start_embed.add_field(name='ПРИМЕЧАНИЕ', value=self.note[:1000], inline=False)
        start_embed.set_footer(text=f'{interaction.guild.name} • Sonic Terrible')

        try:
            await interaction.channel.send(
                content=' '.join(mentions),
                embed=start_embed,
                allowed_mentions=discord.AllowedMentions(users=True, roles=False, everyone=False)
            )
        except discord.Forbidden:
            await interaction.response.send_message(
                'Не удалось опубликовать начало рейда: нет прав на отправку сообщений.', ephemeral=True
            )
            return
        except discord.HTTPException as e:
            await interaction.response.send_message(
                f'Не удалось опубликовать начало рейда: {e}', ephemeral=True
            )
            return

        self.started = True
        self.closed = True
        for child in self.children:
            child.disabled = True
        await interaction.response.edit_message(embed=self.build_embed(interaction.guild), view=self)
        await send_log(interaction.guild, build_embed(
            title='Рейд начат',
            color=discord.Color.blurple(),
            guild=interaction.guild,
            moderator=interaction.user,
            reason=self.title,
            extra_fields=[('Участники', str(len(self.participants)), True)]
        ))

    @discord.ui.button(label='Закрыть набор', emoji='🔒', style=discord.ButtonStyle.gray)
    async def close_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not self.is_host_or_admin(interaction.user):
            await interaction.response.send_message(
                '❌ Закрыть набор может только организатор или админ.',
                ephemeral=True
            )
            return
        self.closed = not self.closed
        button.label = 'Открыть набор' if self.closed else 'Закрыть набор'
        button.emoji = '🔓' if self.closed else '🔒'
        await self.update_card(interaction)
        await interaction.followup.send(
            '🔒 Набор закрыт.' if self.closed else '🔓 Набор снова открыт.',
            ephemeral=True
        )


@bot.tree.command(name='raid', description='Создать регистрацию на рейд/сбор клана')
@app_commands.default_permissions(moderate_members=True)
@app_commands.describe(
    title='Название рейда/сбора',
    when_str='Когда собираемся (например, Сегодня 20:00 МСК)',
    max_slots='Сколько мест в основном составе (1-100)',
    role1='Первая роль для пинга (необязательно)',
    role2='Вторая роль для пинга (необязательно)',
    role3='Третья роль для пинга (необязательно)',
    note='Требования, сбор в войсе и т.д.'
)
async def raid_cmd(
    interaction: discord.Interaction,
    title: str,
    when_str: str,
    max_slots: app_commands.Range[int, 1, 100] = 15,
    role1: discord.Role | None = None,
    role2: discord.Role | None = None,
    role3: discord.Role | None = None,
    note: str = 'Не указано'
):
    if interaction.guild is None:
        await interaction.response.send_message('❌ Команда только для сервера.', ephemeral=True)
        return

    view = RaidView(
        host=interaction.user,
        title=title,
        when_str=when_str,
        max_slots=max_slots,
        note=note
    )

    roles = [r for r in (role1, role2, role3) if r is not None]

    embed = view.build_embed(interaction.guild)
    if roles:
        mentions = ' '.join(r.mention for r in roles)
        content = f'{mentions}, новый сбор!'
        allowed = discord.AllowedMentions(roles=True, everyone=True)
    else:
        content = None
        allowed = discord.AllowedMentions.none()

    await interaction.response.send_message('✅ Карточка рейда создана.', ephemeral=True)
    await interaction.channel.send(content=content, embed=embed, view=view, allowed_mentions=allowed)

    log_embed = build_embed(
        title='⚔️ Создан рейд/сбор',
        color=discord.Color.blurple(),
        guild=interaction.guild,
        moderator=interaction.user,
        reason=f'{title} | {when_str}',
        extra_fields=[
            ('👥 Слоты', f'`{max_slots}`', True),
            ('📺 Канал', interaction.channel.mention, True),
            ('🔔 Пинги', ', '.join(r.mention for r in roles) if roles else 'Без пинга', False)
        ]
    )
    await send_log(interaction.guild, log_embed)


# =========================================================
# АНКЕТА ДЛЯ ТИКЕТОВ
# =========================================================

ANKETA_QUESTIONS = [
    "1. Расскажи про актив в дс и тсб.",
    "2. Сколько килов?",
    "3. Когда ты начал(а) играть?",
    "4. Умеешь ли ты делать течи (если да — то какие?)?",
    "5. Ник или ссылку на рб акк (это основной акк?).",
    "6. Сможешь ли ты пойти на приватку показать на что ты способен(на)?",
    "7. Сможешь ли ты поставить в ник ST, если нет — то почему?",
    "8. Ты хочешь сделать наш клан основным?",
    "9. В каких ты был(а) ещё кланах до нас?"
]

ANKETA_TEXT = "\n".join(ANKETA_QUESTIONS)


class AnketaCopyView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label='Текст для копирования', emoji='📋', style=discord.ButtonStyle.gray, custom_id='anketa_copy_btn')
    async def copy_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_message(
            f'```text\n{ANKETA_TEXT}\n```',
            ephemeral=True
        )


async def post_anketa(channel: discord.TextChannel | discord.Thread, role: discord.Role | None = None):
    embed = discord.Embed(
        title='📋 Анкета для вступления в клан',
        description=ANKETA_TEXT,
        color=discord.Color.blurple(),
        timestamp=datetime.datetime.now(datetime.timezone.utc)
    )
    if bot.user:
        embed.set_author(
            name='Sonic Terrible • Набор в клан',
            icon_url=bot.user.display_avatar.url
        )
    guild = channel.guild
    if guild and guild.icon:
        embed.set_footer(text=f'{guild.name} • ST Guardian', icon_url=guild.icon.url)

    content = f'{role.mention}, новая заявка — проверьте!' if role else None
    allowed = discord.AllowedMentions(roles=True) if role else discord.AllowedMentions.none()

    try:
        await channel.send(
            content=content,
            embed=embed,
            view=AnketaCopyView(),
            allowed_mentions=allowed
        )
    except discord.Forbidden:
        print(f'Нет прав отправить анкету в канал #{channel.name}')
    except Exception as e:
        print(f'Ошибка отправки анкеты: {e}')


@bot.event
async def on_guild_channel_create(channel):
    if not isinstance(channel, (discord.TextChannel, discord.Thread)):
        return
    name = channel.name.lower()
    keywords = ('ticket', 'тикет', 'заявк', 'anketa', 'анкета', 'apply')
    if any(k in name for k in keywords):
        await asyncio.sleep(2)
        await post_anketa(channel)


@bot.tree.command(name='anketa', description='Отправить анкету для вступления в клан в текущий чат')
@app_commands.default_permissions(moderate_members=True)
@app_commands.describe(role='Роль, которую пинговать вместе с анкетой (необязательно)')
async def anketa_cmd(interaction: discord.Interaction, role: discord.Role | None = None):
    await interaction.response.defer(ephemeral=True)
    await post_anketa(interaction.channel, role=role)
    await interaction.followup.send('✅ Анкета отправлена в чат.', ephemeral=True)


# =========================================================
# РЕЗУЛЬТАТЫ РЕЙДОВ (/raid_result)
# =========================================================

@bot.tree.command(name='set_results_channel', description='Назначить канал для результатов рейдов')
@app_commands.default_permissions(manage_guild=True)
@app_commands.describe(channel='Канал для публикации результатов рейдов')
async def set_results_channel(interaction: discord.Interaction, channel: discord.TextChannel):
    results_config[str(interaction.guild.id)] = channel.id
    save_json(RESULTS_CONFIG_FILE, results_config)
    await interaction.response.send_message(
        f'✅ Канал результатов рейдов установлен: {channel.mention}',
        ephemeral=True
    )


@bot.tree.command(name='raid_result', description='Опубликовать итоговый результат рейда')
@app_commands.default_permissions(moderate_members=True)
@app_commands.describe(
    duration='Продолжительность рейда (например: 35 минут или 1 час 20 минут)',
    status='Итог рейда',
    mvp='Участник, выбранный MVP',
    line_mvp='Участник, выбранный Line MVP',
    ally='Союзники (можно указать несколько)',
    enemy='Противники (можно указать несколько)',
    screenshot='Общий скриншот результата рейда',
    channel='Куда отправить результат (по умолчанию — настроенный канал)'
)
@app_commands.choices(status=[
    app_commands.Choice(name='WIN', value='WIN'),
    app_commands.Choice(name='LOOSE', value='LOOSE')
])
async def raid_result_cmd(
    interaction: discord.Interaction,
    duration: str,
    status: app_commands.Choice[str],
    mvp: discord.Member,
    line_mvp: discord.Member,
    ally: str,
    enemy: str,
    screenshot: discord.Attachment,
    channel: discord.TextChannel | None = None
):
    if interaction.guild is None:
        await interaction.response.send_message('Команда доступна только на сервере.', ephemeral=True)
        return

    if not screenshot.content_type or not screenshot.content_type.startswith('image/'):
        await interaction.response.send_message(
            'Прикрепи изображение со скриншотом результата рейда.',
            ephemeral=True
        )
        return

    target_channel = channel
    if target_channel is None:
        saved_id = results_config.get(str(interaction.guild.id))
        if saved_id:
            target_channel = interaction.guild.get_channel(int(saved_id))
            if target_channel is None:
                try:
                    fetched = await interaction.guild.fetch_channel(int(saved_id))
                    target_channel = fetched if isinstance(fetched, discord.TextChannel) else None
                except (discord.NotFound, discord.Forbidden, discord.HTTPException):
                    target_channel = None
    if target_channel is None:
        target_channel = interaction.channel

    if not isinstance(target_channel, (discord.TextChannel, discord.Thread)):
        await interaction.response.send_message('Не удалось определить текстовый канал для публикации.', ephemeral=True)
        return

    # Сразу подтверждаем interaction, чтобы Discord не показывал бесконечную загрузку.
    await interaction.response.defer(ephemeral=True, thinking=True)

    try:
        status_value = status.value.upper()
        is_win = status_value == 'WIN'
        embed = discord.Embed(
            title='ST RAID RESULT',
            color=discord.Color.from_rgb(46, 125, 210) if is_win else discord.Color.from_rgb(190, 65, 65),
            timestamp=datetime.datetime.now(datetime.timezone.utc)
        )
        if bot.user:
            embed.set_author(name='Sonic Terrible • Raid Results', icon_url=bot.user.display_avatar.url)
        embed.add_field(name='STATUS', value=f'**{status.value}**', inline=True)
        embed.add_field(name='DURATION', value=f'**{duration.strip()[:100]}**', inline=True)
        embed.add_field(name='MVP', value=mvp.mention, inline=True)
        embed.add_field(name='LINE MVP', value=line_mvp.mention, inline=True)
        embed.add_field(name='ALLY', value=ally.strip()[:1000] or 'Нет', inline=False)
        embed.add_field(name='ENEMY', value=enemy.strip()[:1000], inline=False)
        embed.set_image(url=screenshot.url)
        embed.set_footer(
            text=f'Reported by {interaction.user.display_name}',
            icon_url=interaction.user.display_avatar.url
        )

        allowed = discord.AllowedMentions(everyone=False, roles=False, users=True)
        try:
            sent_msg = await target_channel.send(embed=embed, allowed_mentions=allowed)
        except discord.Forbidden:
            await interaction.followup.send(
                f'Нет прав на отправку результата в {target_channel.mention}.', ephemeral=True
            )
            return
        except discord.HTTPException as e:
            await interaction.followup.send(f'Не удалось опубликовать результат: {e}', ephemeral=True)
            return

        log_embed = build_embed(
            title='Опубликован результат рейда',
            color=discord.Color.blurple(),
            guild=interaction.guild,
            moderator=interaction.user,
            reason=f'{status.value} | {duration} | MVP: {mvp} | Line MVP: {line_mvp}',
            extra_fields=[
                ('Канал', target_channel.mention, True),
                ('Ссылка', f'[Открыть результат]({sent_msg.jump_url})', True)
            ]
        )
        try:
            await send_log(interaction.guild, log_embed)
        except Exception:
            # Ошибка логирования не должна превращать успешную публикацию в вечную загрузку.
            traceback.print_exc()

        await interaction.followup.send(
            f'Результат рейда опубликован в {target_channel.mention}.', ephemeral=True
        )

    except Exception as exc:
        traceback.print_exc()
        await interaction.followup.send(
            f'Произошла внутренняя ошибка при публикации Raid Result: `{type(exc).__name__}`. Подробности записаны в терминал.',
            ephemeral=True
        )


# =========================================================
# ЛАЙН-ЛИСТ (/linelist)
# =========================================================

def get_lines(guild_id: int) -> dict | None:
    return lines_data.get(str(guild_id))


def save_lines(guild_id: int, data: dict):
    lines_data[str(guild_id)] = data
    save_json(LINES_FILE, lines_data)


def is_staff_member(interaction: discord.Interaction, data: dict) -> bool:
    if interaction.user.guild_permissions.moderate_members or interaction.user.guild_permissions.manage_guild:
        return True
    role_id = data.get('staff_role_id')
    if role_id and interaction.guild:
        role = interaction.guild.get_role(int(role_id))
        if role and role in interaction.user.roles:
            return True
    return False


def build_lines_embed(guild: discord.Guild, data: dict) -> discord.Embed:
    slots = data.get('slots', 50)
    entries = data.get('entries', {})
    is_open = data.get('open', True)
    title = data.get('title', 'LINES FOR LINE LIST')
    occupied = len(entries)

    header = [
        '🟢 **Запись открыта**' if is_open else '🔴 **Запись завершена**',
        f'**LINES · q1–q{slots}**',
        ''
    ]

    slot_lines = []
    for i in range(1, slots + 1):
        key = str(i)
        if key in entries:
            e = entries[key]
            rb = e.get('roblox') or 'не указан'
            slot_lines.append(f'`q{i}` — <@{e["user_id"]}> · `{rb}`')
        else:
            slot_lines.append(f'`q{i}` — свободно')

    footer_line = f'\n**Занято {occupied}/{slots} · запись {"открыта" if is_open else "закрыта"}**'
    full_desc = '\n'.join(header + slot_lines) + footer_line

    if len(full_desc) > 4050:
        full_desc = full_desc[:4000] + '\n... (обрезано из-за лимита Discord)'

    embed = discord.Embed(
        title=title,
        description=full_desc,
        color=discord.Color.green() if is_open else discord.Color.dark_gray(),
        timestamp=datetime.datetime.now(datetime.timezone.utc)
    )
    if guild and guild.icon:
        embed.set_footer(text=f'{guild.name} • Line List System', icon_url=guild.icon.url)
    return embed


class LineJoinModal(discord.ui.Modal, title='Запись на лайн'):
    def __init__(self, current_slot: str = '', current_roblox: str = ''):
        super().__init__()
        self.slot_input = discord.ui.TextInput(
            label='Номер лайна (от 1 до 50)',
            placeholder='Например: 7',
            default=current_slot,
            required=True,
            max_length=4
        )
        self.roblox_input = discord.ui.TextInput(
            label='Твой Roblox-ник',
            placeholder='Например: 123rahc1',
            default=current_roblox,
            required=True,
            max_length=50
        )
        self.add_item(self.slot_input)
        self.add_item(self.roblox_input)

    async def on_submit(self, interaction: discord.Interaction):
        data = get_lines(interaction.guild.id)
        if not data:
            await interaction.response.send_message('❌ Лайн-лист не найден.', ephemeral=True)
            return

        if not data.get('open', True):
            await interaction.response.send_message('🔒 Запись сейчас закрыта.', ephemeral=True)
            return

        raw = self.slot_input.value.strip().lower().replace('q', '').replace(' ', '')
        if not raw.isdigit():
            await interaction.response.send_message('❌ Номер лайна должен быть числом (например, `7`).', ephemeral=True)
            return

        num = int(raw)
        max_slots = data.get('slots', 50)
        if num < 1 or num > max_slots:
            await interaction.response.send_message(f'❌ Доступны лайны от `1` до `{max_slots}`.', ephemeral=True)
            return

        entries = data.get('entries', {})
        key = str(num)

        if key in entries and entries[key]['user_id'] != interaction.user.id:
            await interaction.response.send_message(f'❌ Лайн `q{num}` уже занят <@{entries[key]["user_id"]}>!', ephemeral=True)
            return

        for k, v in list(entries.items()):
            if v['user_id'] == interaction.user.id and k != key:
                del entries[k]

        roblox = self.roblox_input.value.strip()
        entries[key] = {
            'user_id': interaction.user.id,
            'roblox': roblox,
            'discord': str(interaction.user)
        }
        data['entries'] = entries
        save_lines(interaction.guild.id, data)

        try:
            ch = interaction.guild.get_channel(int(data['channel_id']))
            msg = await ch.fetch_message(int(data['message_id']))
            await msg.edit(embed=build_lines_embed(interaction.guild, data), view=LineListView())
        except Exception as e:
            print(f'Ошибка обновления лайн-листа: {e}')

        await interaction.response.send_message(f'✅ Ты записан на `q{num}` · Roblox: `{roblox}`', ephemeral=True)


class RobloxNickModal(discord.ui.Modal, title='Изменить Roblox-ник'):
    def __init__(self, current_roblox: str = ''):
        super().__init__()
        self.nick = discord.ui.TextInput(
            label='Новый Roblox-ник',
            default=current_roblox,
            required=True,
            max_length=50
        )
        self.add_item(self.nick)

    async def on_submit(self, interaction: discord.Interaction):
        data = get_lines(interaction.guild.id)
        if not data:
            await interaction.response.send_message('❌ Лайн-лист не найден.', ephemeral=True)
            return

        entries = data.get('entries', {})
        found_key = None
        for k, v in entries.items():
            if v['user_id'] == interaction.user.id:
                found_key = k
                break

        if not found_key:
            await interaction.response.send_message('❌ Сначала займи лайн кнопкой «Изменить лайн».', ephemeral=True)
            return

        entries[found_key]['roblox'] = self.nick.value.strip()
        data['entries'] = entries
        save_lines(interaction.guild.id, data)

        try:
            ch = interaction.guild.get_channel(int(data['channel_id']))
            msg = await ch.fetch_message(int(data['message_id']))
            await msg.edit(embed=build_lines_embed(interaction.guild, data), view=LineListView())
        except Exception:
            pass

        await interaction.response.send_message(f'✅ Roblox-ник обновлён: `{self.nick.value.strip()}`', ephemeral=True)


class StaffSlotSelect(discord.ui.Select):
    def __init__(self, data: dict):
        self.data = data
        entries = data.get('entries', {})
        options = []
        for key in sorted(entries.keys(), key=lambda x: int(x)):
            e = entries[key]
            options.append(
                discord.SelectOption(
                    label=f'Снять q{key}',
                    description=f'{e.get("discord", "")} · {e.get("roblox", "")}',
                    value=key
                )
            )
        if not options:
            options.append(discord.SelectOption(label='Нет занятых лайнов', value='none'))
        options.append(discord.SelectOption(label='🧹 Очистить все лайны', value='clear_all'))
        super().__init__(placeholder='Выбери лайн для снятия...', options=options[:25])

    async def callback(self, interaction: discord.Interaction):
        data = get_lines(interaction.guild.id)
        if not data:
            await interaction.response.send_message('❌ Лайн-лист не найден.', ephemeral=True)
            return
        entries = data.get('entries', {})
        val = self.values[0]
        if val == 'none':
            await interaction.response.send_message('Список пуст.', ephemeral=True)
            return
        if val == 'clear_all':
            entries.clear()
            msg_text = '🧹 Все лайны очищены.'
        else:
            removed = entries.pop(val, None)
            msg_text = f'✅ Снят игрок с `q{val}` ({removed.get("roblox") if removed else ""}).'
        data['entries'] = entries
        save_lines(interaction.guild.id, data)

        try:
            ch = interaction.guild.get_channel(int(data['channel_id']))
            msg = await ch.fetch_message(int(data['message_id']))
            await msg.edit(embed=build_lines_embed(interaction.guild, data), view=LineListView())
        except Exception:
            pass
        await interaction.response.send_message(msg_text, ephemeral=True)


class StaffManageView(discord.ui.View):
    def __init__(self, data: dict):
        super().__init__(timeout=120)
        self.add_item(StaffSlotSelect(data))


class LineListView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label='Изменить лайн', style=discord.ButtonStyle.primary, custom_id='linelist_join')
    async def join_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        data = get_lines(interaction.guild.id)
        if not data:
            await interaction.response.send_message('❌ Лайн-лист не настроен.', ephemeral=True)
            return
        cur_slot = ''
        cur_rb = ''
        for k, v in data.get('entries', {}).items():
            if v['user_id'] == interaction.user.id:
                cur_slot = k
                cur_rb = v.get('roblox', '')
                break
        await interaction.response.send_modal(LineJoinModal(cur_slot, cur_rb))

    @discord.ui.button(label='Roblox-ник', style=discord.ButtonStyle.secondary, custom_id='linelist_nick')
    async def nick_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        data = get_lines(interaction.guild.id)
        if not data:
            await interaction.response.send_message('❌ Лайн-лист не настроен.', ephemeral=True)
            return
        cur_rb = ''
        for v in data.get('entries', {}).values():
            if v['user_id'] == interaction.user.id:
                cur_rb = v.get('roblox', '')
                break
        await interaction.response.send_modal(RobloxNickModal(cur_rb))

    @discord.ui.button(label='Я вышел', style=discord.ButtonStyle.secondary, custom_id='linelist_leave')
    async def leave_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        data = get_lines(interaction.guild.id)
        if not data:
            await interaction.response.send_message('❌ Лайн-лист не найден.', ephemeral=True)
            return
        entries = data.get('entries', {})
        found_key = None
        for k, v in list(entries.items()):
            if v['user_id'] == interaction.user.id:
                found_key = k
                del entries[k]
                break
        if not found_key:
            await interaction.response.send_message('❌ Ты не записан ни на один лайн.', ephemeral=True)
            return
        data['entries'] = entries
        save_lines(interaction.guild.id, data)
        try:
            await interaction.message.edit(embed=build_lines_embed(interaction.guild, data), view=LineListView())
        except Exception:
            pass
        await interaction.response.send_message(f'✅ Ты освободил лайн `q{found_key}`.', ephemeral=True)

    @discord.ui.button(label='Управление стаффа', style=discord.ButtonStyle.secondary, custom_id='linelist_staff')
    async def staff_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        data = get_lines(interaction.guild.id)
        if not data or not is_staff_member(interaction, data):
            await interaction.response.send_message('❌ Только для стаффа/модераторов.', ephemeral=True)
            return
        await interaction.response.send_message(
            '🛠️ **Управление стаффа:** выбери лайн для снятия или очистку:',
            view=StaffManageView(data),
            ephemeral=True
        )

    @discord.ui.button(label='Завершить запись', style=discord.ButtonStyle.danger, custom_id='linelist_toggle')
    async def toggle_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        data = get_lines(interaction.guild.id)
        if not data or not is_staff_member(interaction, data):
            await interaction.response.send_message('❌ Только для стаффа/модераторов.', ephemeral=True)
            return
        data['open'] = not data.get('open', True)
        save_lines(interaction.guild.id, data)
        button.label = 'Открыть запись' if not data['open'] else 'Завершить запись'
        button.style = discord.ButtonStyle.success if not data['open'] else discord.ButtonStyle.danger
        try:
            await interaction.message.edit(embed=build_lines_embed(interaction.guild, data), view=LineListView())
        except Exception:
            pass
        status = 'открыта 🟢' if data['open'] else 'завершена 🔴'
        await interaction.response.send_message(f'Запись теперь **{status}**.', ephemeral=True)


@bot.tree.command(name='linelist', description='Создать список лайнов (Line List) для записи игроков')
@app_commands.default_permissions(moderate_members=True)
@app_commands.describe(
    title='Заголовок списка',
    slots='Сколько лайнов (1–100)',
    ping='Кого пингануть при создании',
    role='Роль стаффа (необязательно)'
)
@app_commands.choices(ping=[
    app_commands.Choice(name='@here', value='here'),
    app_commands.Choice(name='@everyone', value='everyone'),
    app_commands.Choice(name='Без пинга', value='none')
])
async def linelist_cmd(
    interaction: discord.Interaction,
    title: str = 'LINES FOR LINE LIST',
    slots: app_commands.Range[int, 1, 100] = 50,
    ping: app_commands.Choice[str] | None = None,
    role: discord.Role | None = None
):
    await interaction.response.defer(ephemeral=True)
    data = {
        'title': title,
        'slots': slots,
        'open': True,
        'channel_id': interaction.channel.id,
        'message_id': 0,
        'staff_role_id': role.id if role else None,
        'entries': {}
    }

    embed = build_lines_embed(interaction.guild, data)
    ping_val = ping.value if ping else 'here'

    if role:
        content = role.mention
        allowed = discord.AllowedMentions(roles=True)
    elif ping_val == 'here':
        content = '@here'
        allowed = discord.AllowedMentions(everyone=True)
    elif ping_val == 'everyone':
        content = '@everyone'
        allowed = discord.AllowedMentions(everyone=True)
    else:
        content = None
        allowed = discord.AllowedMentions.none()

    msg = await interaction.channel.send(
        content=content,
        embed=embed,
        view=LineListView(),
        allowed_mentions=allowed
    )
    data['message_id'] = msg.id
    save_lines(interaction.guild.id, data)
    await interaction.followup.send('✅ Лайн-лист создан и сохранён.', ephemeral=True)


# =========================================================
# ACTIVE CHECK (/active_check + /active_check_finish)
# =========================================================

def save_active_checks():
    save_json(ACTIVE_CHECKS_FILE, active_checks)


class IndividualConfirmView(discord.ui.View):
    def __init__(self, check_id: str, member_id: int, action: str, moderator_id: int):
        super().__init__(timeout=120)
        self.check_id = str(check_id)
        self.member_id = int(member_id)
        self.action = action
        self.moderator_id = int(moderator_id)
        for item in self.children:
            if isinstance(item, discord.ui.Button):
                item.custom_id = f'ac_confirm_{self.check_id}_{self.member_id}_{self.action}_{item.label.lower()}'[:100]

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.moderator_id:
            await interaction.response.send_message('Это подтверждение доступно только инициатору действия.', ephemeral=True)
            return False
        if not (interaction.user.guild_permissions.moderate_members or interaction.user.guild_permissions.manage_guild):
            await interaction.response.send_message('Недостаточно прав для управления Active Check.', ephemeral=True)
            return False
        return True

    @discord.ui.button(label='Confirm', style=discord.ButtonStyle.danger)
    async def confirm_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        check = active_checks.get(self.check_id)
        if not check or not check.get('finished'):
            await interaction.response.send_message('Active Check не найден или ещё не завершён.', ephemeral=True)
            return
        if check.get('admin_action_done') or check.get('ignored'):
            await interaction.response.send_message('Управление этим Active Check уже закрыто.', ephemeral=True)
            return
        if check.get('action_in_progress'):
            await interaction.response.send_message('Другое действие уже выполняется.', ephemeral=True)
            return

        check['action_in_progress'] = {'actor_id': interaction.user.id, 'action': self.action, 'member_id': self.member_id}
        save_active_checks()
        await interaction.response.defer(ephemeral=True)
        member = interaction.guild.get_member(self.member_id)
        if member is None:
            check.pop('action_in_progress', None)
            save_active_checks()
            await interaction.followup.send('Участник больше не находится на сервере. Наказание не применено.', ephemeral=True)
            return

        reason = 'Пропуск Active Check'
        try:
            if self.action == 'warn':
                new_id, total = await apply_warn_to_member(interaction.guild, member, interaction.user, reason)
                result = f'Варн #{new_id} ({total}/3) выдан участнику {member.mention}.'
            elif self.action == 'timeout':
                await member.timeout(datetime.timedelta(minutes=10), reason=reason)
                result = f'Участник {member.mention} получил тайм-аут на 10 минут.'
            else:
                await member.kick(reason=reason)
                result = f'Участник {member} исключён с сервера.'
        except discord.Forbidden:
            check.pop('action_in_progress', None)
            save_active_checks()
            await interaction.followup.send('Не хватает прав бота или его роль ниже роли участника. Наказание не применено.', ephemeral=True)
            return
        except Exception as e:
            check.pop('action_in_progress', None)
            save_active_checks()
            await interaction.followup.send(f'Не удалось применить наказание: {e}', ephemeral=True)
            return

        check.pop('action_in_progress', None)
        check['admin_action_done'] = True
        check['admin_action'] = {'type': self.action, 'member_id': self.member_id, 'actor_id': interaction.user.id, 'timestamp': int(time.time())}
        save_active_checks()
        await disable_active_result_controls(interaction.guild, self.check_id)
        for child in self.children:
            child.disabled = True
        await interaction.message.edit(content='Наказание применено. Управление Active Check закрыто.', view=self)
        await interaction.followup.send(result, ephemeral=True)

    @discord.ui.button(label='Cancel', style=discord.ButtonStyle.secondary)
    async def cancel_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        for child in self.children:
            child.disabled = True
        await interaction.response.edit_message(content='Действие отменено. Active Check остаётся доступен для управления.', view=self)


class IndividualPunishView(discord.ui.View):
    def __init__(self, check_id: str, member_id: int, moderator_id: int):
        super().__init__(timeout=120)
        self.check_id = str(check_id)
        self.member_id = int(member_id)
        self.moderator_id = int(moderator_id)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.moderator_id:
            await interaction.response.send_message('Это меню доступно только инициатору действия.', ephemeral=True)
            return False
        if not (interaction.user.guild_permissions.moderate_members or interaction.user.guild_permissions.manage_guild):
            await interaction.response.send_message('Недостаточно прав для управления Active Check.', ephemeral=True)
            return False
        return True

    async def ask_confirmation(self, interaction: discord.Interaction, action: str, label: str):
        member = interaction.guild.get_member(self.member_id)
        if member is None:
            await interaction.response.send_message('Участник больше не находится на сервере.', ephemeral=True)
            return
        await interaction.response.send_message(
            f'Подтверди наказание участника {member.mention}.\n'
            f'**Действие:** {label}\n**Причина:** Пропуск Active Check',
            view=IndividualConfirmView(self.check_id, self.member_id, action, self.moderator_id),
            ephemeral=True
        )

    @discord.ui.button(label='Warn', style=discord.ButtonStyle.blurple, row=0)
    async def warn_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self.ask_confirmation(interaction, 'warn', 'Warn')

    @discord.ui.button(label='Timeout · 10 min', style=discord.ButtonStyle.secondary, row=0)
    async def timeout_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self.ask_confirmation(interaction, 'timeout', 'Timeout · 10 min')

    @discord.ui.button(label='Kick', style=discord.ButtonStyle.danger, row=0)
    async def kick_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self.ask_confirmation(interaction, 'kick', 'Kick')


class MissedSelect(discord.ui.Select):
    def __init__(self, missed_ids: list[int], guild: discord.Guild | None, check_id: str):
        options = []
        for uid in missed_ids[:25]:
            member = guild.get_member(uid) if guild else None
            name = member.display_name if member else str(uid)
            options.append(discord.SelectOption(label=name[:100], value=str(uid)))
        super().__init__(
            placeholder='Выбрать пропустившего...',
            options=options,
            row=1,
            custom_id=f'active_missed_select_{check_id}'[:100]
        )
        self.check_id = str(check_id)

    async def callback(self, interaction: discord.Interaction):
        uid = int(self.values[0])
        member = interaction.guild.get_member(uid)
        if not member:
            await interaction.response.send_message('Участник уже не на сервере.', ephemeral=True)
            return
        await interaction.response.send_message(
            f'Выбери наказание для {member.mention}:',
            view=IndividualPunishView(self.check_id, uid, interaction.user.id),
            ephemeral=True
        )


async def disable_active_result_controls(guild: discord.Guild, check_id: str):
    check = active_checks.get(str(check_id)) or {}
    try:
        channel = guild.get_channel(int(check.get('result_channel_id') or check.get('channel_id')))
        if channel is None:
            channel = await guild.fetch_channel(int(check.get('result_channel_id') or check.get('channel_id')))
        result_message_id = check.get('result_message_id')
        if result_message_id:
            message = await channel.fetch_message(int(result_message_id))
            view = ActiveResultView(str(check_id), force_disabled=True)
            await message.edit(view=view)
    except Exception as e:
        print(f'[ActiveCheck] Не удалось отключить кнопки результата: {e}')


class ActiveResultView(discord.ui.View):
    def __init__(self, check_id: str, force_disabled: bool = False):
        super().__init__(timeout=None)
        self.check_id = str(check_id)
        check = active_checks.get(self.check_id) or {}
        self.force_disabled = force_disabled or bool(
            check.get('admin_action_done') or check.get('ignored') or
            check.get('punished_warn') or check.get('punished_timeout') or check.get('punished_kick')
        )
        for item in self.children:
            if isinstance(item, discord.ui.Button):
                suffix = {
                    'Warn all': 'warn_all',
                    'Timeout all · 1h': 'timeout_all',
                    'Kick all': 'kick_all',
                    'Ignore': 'ignore'
                }.get(item.label, 'action')
                item.custom_id = f'active_{self.check_id}_{suffix}'[:100]
        missed_ids = check.get('missed_ids', [])
        guild = bot.get_guild(int(check['guild_id'])) if check.get('guild_id') else None
        if missed_ids and not self.force_disabled:
            self.add_item(MissedSelect(missed_ids, guild, self.check_id))
        for item in self.children:
            if isinstance(item, discord.ui.Button):
                item.disabled = self.force_disabled

    def get_check(self):
        return active_checks.get(self.check_id)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        check = self.get_check()
        if not (interaction.user.guild_permissions.moderate_members or interaction.user.guild_permissions.manage_guild):
            await interaction.response.send_message('Только модераторы могут обрабатывать Active Check.', ephemeral=True)
            return False
        if not check or check.get('admin_action_done') or check.get('ignored'):
            await interaction.response.send_message('Управление этим Active Check уже закрыто.', ephemeral=True)
            return False
        if check.get('action_in_progress'):
            await interaction.response.send_message('Другое действие уже выполняется.', ephemeral=True)
            return False
        return True

    async def run_mass_action(self, interaction: discord.Interaction, action: str):
        check = self.get_check()
        if not check or check.get('admin_action_done') or check.get('ignored') or check.get('action_in_progress'):
            await interaction.response.send_message('Управление этим Active Check уже закрыто или занято.', ephemeral=True)
            return
        missed_ids = check.get('missed_ids', [])
        if not missed_ids:
            await interaction.response.send_message('Пропустивших нет.', ephemeral=True)
            return
        check['action_in_progress'] = {'actor_id': interaction.user.id, 'action': action}
        save_active_checks()
        await interaction.response.defer(ephemeral=True)
        ok_count = 0
        fail_count = 0
        for uid in missed_ids:
            member = interaction.guild.get_member(int(uid))
            if member is None:
                fail_count += 1
                continue
            try:
                if action == 'warn':
                    await apply_warn_to_member(interaction.guild, member, interaction.user, 'Пропуск Active Check')
                elif action == 'timeout':
                    await member.timeout(datetime.timedelta(hours=1), reason='Пропуск Active Check')
                else:
                    await member.kick(reason='Пропуск Active Check')
                ok_count += 1
            except Exception as e:
                fail_count += 1
                print(f'[ActiveCheck] {action} failed for {uid}: {e}')
        check.pop('action_in_progress', None)
        if ok_count:
            check['admin_action_done'] = True
            check['admin_action'] = {'type': action, 'actor_id': interaction.user.id, 'timestamp': int(time.time()), 'success_count': ok_count, 'fail_count': fail_count}
            save_active_checks()
            await disable_active_result_controls(interaction.guild, self.check_id)
        else:
            save_active_checks()
        await interaction.followup.send(
            f'Обработано успешно: `{ok_count}` | Ошибок: `{fail_count}`.' +
            (' Управление Active Check закрыто.' if ok_count else ' Ни одно наказание не применено; кнопки остались доступны.'),
            ephemeral=True
        )

    @discord.ui.button(label='Warn all', style=discord.ButtonStyle.blurple, row=0)
    async def warn_all_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self.run_mass_action(interaction, 'warn')

    @discord.ui.button(label='Timeout all · 1h', style=discord.ButtonStyle.secondary, row=0)
    async def timeout_all_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self.run_mass_action(interaction, 'timeout')

    @discord.ui.button(label='Kick all', style=discord.ButtonStyle.danger, row=0)
    async def kick_all_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self.run_mass_action(interaction, 'kick')

    @discord.ui.button(label='Ignore', style=discord.ButtonStyle.secondary, row=2)
    async def ignore_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        check = self.get_check()
        if not check or check.get('action_in_progress') or check.get('admin_action_done'):
            await interaction.response.send_message('Управление уже закрыто или занято.', ephemeral=True)
            return
        check['ignored'] = True
        check['admin_action_done'] = True
        check['admin_action'] = {'type': 'ignore', 'actor_id': interaction.user.id, 'timestamp': int(time.time())}
        save_active_checks()
        for item in self.children:
            item.disabled = True
        await interaction.response.edit_message(view=self)
        await interaction.followup.send('Active Check закрыт без наказаний.', ephemeral=True)


async def finish_active_check(guild: discord.Guild, message_id: str):
    try:
        check = active_checks.get(str(message_id))
        if not check:
            return None, '❌ Чек не найден.'

        channel = guild.get_channel(int(check['channel_id']))
        if channel is None:
            try:
                channel = await guild.fetch_channel(int(check['channel_id']))
            except Exception as e:
                print(f'[ActiveCheck] Ошибка получения канала: {e}')
                return None, '❌ Канал чека не найден.'

        try:
            msg = await channel.fetch_message(int(message_id))
        except discord.Forbidden:
            return None, '❌ У бота нет прав на чтение истории сообщений в этом канале.'
        except Exception as e:
            print(f'[ActiveCheck] Ошибка получения сообщения: {e}')
            return None, '❌ Не удалось получить сообщение чека.'

        if check.get('finished'):
            if check.get('ignored'):
                return None, 'ℹ️ Этот чек уже закрыт (проигнорирован).'
            if check.get('result_message_id'):
                try:
                    existing = await channel.fetch_message(int(check['result_message_id']))
                    return existing, 'ℹ️ Результат этого Active Check уже опубликован.'
                except Exception:
                    pass
            view = ActiveResultView(str(message_id))
            try:
                bot.add_view(view)
            except Exception as e:
                print(f'[ActiveCheck] add_view (already finished): {e}')
            passed_ids = check.get('passed_ids', [])
            missed_ids = check.get('missed_ids', [])
            needed = int(check.get('needed', 0))
            passed_count = len(passed_ids)
            passed = passed_count >= needed
            embed = discord.Embed(
                title='ACTIVE CHECK',
                description='**Норма выполнена**' if passed else '**Норма не выполнена**',
                color=discord.Color.from_rgb(55, 125, 210) if passed else discord.Color.from_rgb(190, 65, 65),
                timestamp=datetime.datetime.now(datetime.timezone.utc)
            )
            embed.add_field(name='РЕЗУЛЬТАТ', value=f'**{passed_count} / {needed}**', inline=True)
            embed.add_field(name='ОТМЕТИЛИСЬ', value=f'`{passed_count}`', inline=True)
            embed.add_field(name='ПРОПУСТИЛИ', value=f'`{len(missed_ids)}`', inline=True)
            embed.add_field(name=f'Отметились · {passed_count}', value=' '.join(f'<@{uid}>' for uid in passed_ids[:40]) or '—', inline=False)
            embed.add_field(name=f'Пропустили · {len(missed_ids)}', value=' '.join(f'<@{uid}>' for uid in missed_ids[:40]) or '—', inline=False)
            embed.set_footer(text=f'{guild.name} • Active Check')
            sent = await channel.send(embed=embed, view=view)
            check['result_message_id'] = sent.id
            check['result_channel_id'] = channel.id
            save_active_checks()
            return sent, 'ℹ️ Карточка результата восстановлена.'

        reacted_ids = set()
        try:
            print(f'[ActiveCheck] Сообщение ID {message_id}, реакции: {msg.reactions}')
            reaction = next((r for r in msg.reactions if str(r.emoji) == '✅'), None)
            if reaction is None:
                print('[ActiveCheck] Реакция ✅ не найдена в msg.reactions')
            else:
                async for u in reaction.users():
                    print(f'[ActiveCheck] Пользователь с реакцией: {u} (bot={u.bot})')
                    if not u.bot:
                        reacted_ids.add(u.id)
        except discord.Forbidden as e:
            print(f'[ActiveCheck] Forbidden при сборе реакций: {e}')
            return None, f'❌ Нет прав на чтение реакций: {e}'
        except Exception as e:
            print(f'[ActiveCheck] Ошибка при сборе реакций: {type(e).__name__}: {e}')
            traceback.print_exc()
            return None, f'❌ Ошибка при сборе реакций: {e}'

        target_ids = [int(uid) for uid in check.get('target_ids', [])]
        passed_ids = [uid for uid in target_ids if uid in reacted_ids]
        missed_ids = [uid for uid in target_ids if uid not in reacted_ids]

        check['finished'] = True
        check['finished_at'] = int(time.time())
        check['passed_ids'] = passed_ids
        check['missed_ids'] = missed_ids
        save_active_checks()

        needed = int(check.get('needed', 0))
        color = discord.Color.green() if len(passed_ids) >= needed else discord.Color.red()
        status_text = '✅ Норма выполнена' if len(passed_ids) >= needed else '⚠️ Норма НЕ выполнена'

        embed = discord.Embed(
            title='ACTIVE CHECK',
            description='**Норма выполнена**' if len(passed_ids) >= needed else '**Норма не выполнена**',
            color=discord.Color.from_rgb(55, 125, 210) if len(passed_ids) >= needed else discord.Color.from_rgb(190, 65, 65),
            timestamp=datetime.datetime.now(datetime.timezone.utc)
        )
        if bot.user:
            embed.set_author(name='SONIC TERRIBLE', icon_url=bot.user.display_avatar.url)

        passed_text = ' '.join(f'<@{uid}>' for uid in passed_ids[:40]) or '—'
        if len(passed_ids) > 40:
            passed_text += f' ... и ещё {len(passed_ids) - 40}'
        missed_text = ' '.join(f'<@{uid}>' for uid in missed_ids[:40]) or '—'
        if len(missed_ids) > 40:
            missed_text += f' ... и ещё {len(missed_ids) - 40}'

        embed.add_field(name='РЕЗУЛЬТАТ', value=f'**{len(passed_ids)} / {needed}**', inline=True)
        embed.add_field(name='ОТМЕТИЛИСЬ', value=f'`{len(passed_ids)}`', inline=True)
        embed.add_field(name='ПРОПУСТИЛИ', value=f'`{len(missed_ids)}`', inline=True)
        embed.add_field(name=f'Отметились · {len(passed_ids)}', value=passed_text, inline=False)
        embed.add_field(name=f'Пропустили · {len(missed_ids)}', value=missed_text, inline=False)
        if guild.icon:
            embed.set_footer(text=f'{guild.name} • Active Check', icon_url=guild.icon.url)

        view = ActiveResultView(str(message_id))
        try:
            bot.add_view(view)
        except Exception as e:
            print(f'[ActiveCheck] add_view: {e}')

        try:
            sent = await channel.send(embed=embed, view=view)
            check['result_message_id'] = sent.id
            check['result_channel_id'] = channel.id
            save_active_checks()
        except discord.Forbidden:
            return None, '❌ Нет прав на отправку результата в канал чека.'
        except Exception as e:
            print(f'[ActiveCheck] Ошибка отправки результата: {e}')
            return None, f'❌ Ошибка отправки результата: {e}'

        log_embed = build_embed(
            title='📊 Active Check завершён',
            color=color,
            guild=guild,
            moderator=check.get('author_name') or '—',
            reason=f'Сдали: {len(passed_ids)}/{needed} | Пропустили: {len(missed_ids)}',
            extra_fields=[
                ('✅ Сдали', passed_text[:1024], False),
                ('❌ Пропустили', missed_text[:1024], False)
            ]
        )
        await send_log(guild, log_embed)

        return sent, None
    except Exception as e:
        print('[ActiveCheck] Критическая ошибка finish_active_check:')
        traceback.print_exc()
        return None, f'❌ Критическая ошибка: {e}'


@bot.tree.command(name='active_check', description='Запустить проверку активности (Active Check)')
@app_commands.default_permissions(moderate_members=True)
@app_commands.describe(
    needed='Сколько человек нужно набрать (по умолчанию 25)',
    role1='Первая роль для проверки',
    role2='Вторая роль (необязательно)',
    role3='Третья роль (необязательно)',
    duration_minutes='Через сколько минут автоматически завершить (0 — вручную)',
    screenshot='Картинка/скрин для сообщения (необязательно)'
)
async def active_check_cmd(
    interaction: discord.Interaction,
    role1: discord.Role,
    needed: app_commands.Range[int, 1, 1000] = 25,
    role2: discord.Role | None = None,
    role3: discord.Role | None = None,
    duration_minutes: app_commands.Range[int, 0, 1440] = 0,
    screenshot: discord.Attachment | None = None
):
    await interaction.response.defer(ephemeral=True)
    try:
        roles = [r for r in (role1, role2, role3) if r is not None]

        target_members = []
        seen = set()
        for role in roles:
            for m in role.members:
                if m.bot or m.id in seen:
                    continue
                seen.add(m.id)
                target_members.append(m)

        if not target_members:
            await interaction.followup.send('❌ В выбранных ролях нет участников (кроме ботов).', ephemeral=True)
            return

        file = None
        if screenshot is not None:
            if screenshot.content_type and screenshot.content_type.startswith('image/'):
                file = await screenshot.to_file()
            else:
                await interaction.followup.send('❌ Прикреплённый файл не является изображением.', ephemeral=True)
                return

        mentions = ' '.join(r.mention for r in roles)
        embed = discord.Embed(
            title='ACTIVE CHECK',
            description='Поставьте реакцию ✅ под этим сообщением.',
            color=discord.Color.from_rgb(55, 125, 210),
            timestamp=datetime.datetime.now(datetime.timezone.utc)
        )
        embed.add_field(name='СТАТУС', value='`Активен`', inline=True)
        embed.add_field(name='УЧАСТНИКИ', value=f'`{len(target_members)}`', inline=True)
        embed.add_field(name='НЕОБХОДИМО', value=f'`{needed}`', inline=True)
        embed.add_field(name='ПРОВЕРЯЕМЫЕ РОЛИ', value=', '.join(r.mention for r in roles), inline=False)
        if duration_minutes:
            embed.add_field(name='ЗАВЕРШЕНИЕ', value=f'Автоматически через `{duration_minutes} мин.`', inline=False)
        else:
            embed.add_field(name='ЗАВЕРШЕНИЕ', value='Вручную командой `/active_check_finish`', inline=False)
        if file is not None:
            embed.set_image(url=f'attachment://{file.filename}')
        embed.set_footer(text='SONIC TERRIBLE • ACTIVE CHECK')
        allowed = discord.AllowedMentions(roles=True, users=False, everyone=False)

        msg = await interaction.channel.send(
            content=mentions,
            embed=embed,
            file=file if file else discord.utils.MISSING,
            allowed_mentions=allowed
        )
        await msg.add_reaction('✅')

        active_checks[str(msg.id)] = {
            'message_id': msg.id,
            'channel_id': interaction.channel_id,
            'guild_id': interaction.guild_id,
            'author_id': interaction.user.id,
            'author_name': str(interaction.user),
            'role_ids': [r.id for r in roles],
            'target_ids': [m.id for m in target_members],
            'needed': needed,
            'created_at': int(time.time()),
            'duration_minutes': duration_minutes,
            'finished': False,
            'ignored': False
        }
        save_active_checks()

        if duration_minutes > 0:
            async def delayed_finish():
                await asyncio.sleep(duration_minutes * 60)
                cur = active_checks.get(str(msg.id))
                if cur and not cur.get('finished'):
                    await finish_active_check(interaction.guild, str(msg.id))
            bot.loop.create_task(delayed_finish())

        await interaction.followup.send(
            f'✅ Active Check запущен!\nID сообщения: `{msg.id}`\n'
            f'Целей: `{len(target_members)}` | Нужно: `{needed}`'
            + (f'\nАвтозавершение через `{duration_minutes} мин.`' if duration_minutes else '\nЗавершение: `/active_check_finish`'),
            ephemeral=True
        )
    except Exception as e:
        traceback.print_exc()
        await interaction.followup.send(f'❌ Ошибка запуска Active Check: {e}', ephemeral=True)


@bot.tree.command(name='active_check_finish', description='Завершить Active Check и показать результаты')
@app_commands.default_permissions(moderate_members=True)
@app_commands.describe(message_id='ID сообщения чека (если не указан — последний активный на сервере)')
async def active_check_finish_cmd(
    interaction: discord.Interaction,
    message_id: str | None = None
):
    await interaction.response.defer(ephemeral=True)
    try:
        check_id = None
        if message_id:
            raw = message_id.strip()
            if '/' in raw:
                raw = raw.rstrip('/').split('/')[-1]
            check_id = raw
        else:
            candidates = [
                (k, v) for k, v in active_checks.items()
                if v.get('guild_id') == interaction.guild_id and not v.get('finished')
            ]
            if not candidates:
                await interaction.followup.send('❌ Нет активных чеков для завершения.', ephemeral=True)
                return
            candidates.sort(key=lambda x: x[1].get('created_at', 0), reverse=True)
            check_id = candidates[0][0]

        sent, err = await finish_active_check(interaction.guild, check_id)
        if err:
            await interaction.followup.send(err, ephemeral=True)
        else:
            await interaction.followup.send(
                f'✅ Active Check завершён! Результат: {sent.jump_url}',
                ephemeral=True
            )
    except Exception as e:
        traceback.print_exc()
        await interaction.followup.send(f'❌ Ошибка при завершении Active Check: {e}', ephemeral=True)


# =========================================================
# TEAM HELP / BACKUP (/backup, /backup_list)
# =========================================================

def save_backups():
    save_json(BACKUPS_FILE, backups_db)


def get_guild_backups_data(guild_id: int) -> dict:
    gid = str(guild_id)
    if gid not in backups_db:
        backups_db[gid] = {'counter': 0, 'items': {}}
    return backups_db[gid]


def build_backup_embed(guild: discord.Guild, backup: dict) -> discord.Embed:
    is_open = backup.get('status') == 'open'
    color = discord.Color.blurple() if is_open else discord.Color.dark_gray()

    embed = discord.Embed(
        title=f"🛡️ TEAM HELP • Backup #{backup['num']:04d}",
        color=color,
        timestamp=datetime.datetime.now(datetime.timezone.utc)
    )
    if bot.user:
        embed.set_author(
            name=f'{guild.name} • Backup System',
            icon_url=bot.user.display_avatar.url
        )

    status_text = '🟢 Открыт' if is_open else '🔴 Закрыт (Over)'
    embed.add_field(name='👑 Хост', value=f'<@{backup["host_id"]}>', inline=True)
    embed.add_field(name='📍 Статус', value=status_text, inline=True)

    embed.add_field(
        name='🎯 Противники',
        value=f'```{backup.get("opponents", "Не указано")[:1000]}```',
        inline=False
    )

    responders = backup.get('responders', [])
    if responders:
        resp_text = ' '.join(f'<@{uid}>' for uid in responders[:30])
        if len(responders) > 30:
            resp_text += f' ... и ещё {len(responders) - 30}'
    else:
        resp_text = 'Пока никто не откликнулся'
    embed.add_field(
        name=f'🙋 Откликнулись ({len(responders)})',
        value=resp_text,
        inline=False
    )

    footer_icon = guild.icon.url if guild.icon else None
    embed.set_footer(text=f'{guild.name} • ST Backup', icon_url=footer_icon)
    return embed


class BackupView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    def get_backup(self, interaction: discord.Interaction):
        gdata = get_guild_backups_data(interaction.guild_id)
        return gdata['items'].get(str(interaction.message.id))

    @discord.ui.button(label='Получить ссылку', emoji='🔗', style=discord.ButtonStyle.primary, custom_id='backup_btn_link')
    async def get_link_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        backup = self.get_backup(interaction)
        if not backup:
            await interaction.response.send_message('❌ Запись бэкапа не найдена.', ephemeral=True)
            return
        if backup.get('status') != 'open':
            await interaction.response.send_message('🔒 Этот бэкап уже завершён.', ephemeral=True)
            return

        link = backup.get('link')
        if link:
            msg = f'🔗 **Ссылка на бэкап:**\n{link}\n\n👑 Хост: <@{backup["host_id"]}>'
        else:
            msg = f'ℹ️ Ссылка не указана. Свяжитесь с хостом: <@{backup["host_id"]}>'

        await interaction.response.send_message(msg, ephemeral=True)

    @discord.ui.button(label='Я помогу', emoji='🙋', style=discord.ButtonStyle.success, custom_id='backup_btn_join')
    async def join_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        backup = self.get_backup(interaction)
        if not backup:
            await interaction.response.send_message('❌ Запись бэкапа не найдена.', ephemeral=True)
            return
        if backup.get('status') != 'open':
            await interaction.response.send_message('🔒 Набор уже закрыт.', ephemeral=True)
            return

        responders = backup.setdefault('responders', [])
        uid = interaction.user.id
        if uid in responders:
            responders.remove(uid)
            text = '↩️ Ты убрал свою отметку «Я помогу».'
        else:
            responders.append(uid)
            text = '✅ Ты добавлен в список откликнувшихся!'

        save_backups()
        try:
            await interaction.message.edit(embed=build_backup_embed(interaction.guild, backup))
        except Exception:
            pass
        await interaction.response.send_message(text, ephemeral=True)

    @discord.ui.button(label='Завершить (Over)', emoji='🛑', style=discord.ButtonStyle.secondary, custom_id='backup_btn_over')
    async def over_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        backup = self.get_backup(interaction)
        if not backup:
            await interaction.response.send_message('❌ Запись бэкапа не найдена.', ephemeral=True)
            return

        is_host = interaction.user.id == backup.get('host_id')
        is_staff = interaction.user.guild_permissions.moderate_members or interaction.user.guild_permissions.manage_guild
        if not (is_host or is_staff):
            await interaction.response.send_message('❌ Завершить бэкап может только хост или модератор.', ephemeral=True)
            return

        if backup.get('status') != 'open':
            await interaction.response.send_message('ℹ️ Этот бэкап уже завершён.', ephemeral=True)
            return

        backup['status'] = 'closed'
        backup['closed_at'] = int(time.time())
        backup['closed_by'] = interaction.user.id
        save_backups()

        try:
            await interaction.message.edit(embed=build_backup_embed(interaction.guild, backup))
        except Exception:
            pass

        log_embed = build_embed(
            title='🛑 Backup завершён (Over)',
            color=discord.Color.dark_gray(),
            guild=interaction.guild,
            moderator=interaction.user,
            reason=f'Backup #{backup["num"]:04d} | Противники: {backup.get("opponents", "—")}',
            extra_fields=[
                ('👑 Хост', f'<@{backup["host_id"]}>', True),
                ('🙋 Откликнулись', str(len(backup.get('responders', []))), True)
            ]
        )
        await send_log(interaction.guild, log_embed)
        await interaction.response.send_message('🛑 Бэкап завершён.', ephemeral=True)


@bot.tree.command(name='backup', description='Создать запись Team Help / Backup')
@app_commands.default_permissions(moderate_members=True)
@app_commands.describe(
    opponents='Противники (например: Gospodin, Bartix5352, c20ne)',
    role='Роль для пинга (например @Teamers-Ping)',
    link='Ссылка на приватку/войс (необязательно, скрыта за кнопкой)'
)
async def backup_cmd(
    interaction: discord.Interaction,
    opponents: str,
    role: discord.Role | None = None,
    link: str | None = None
):
    await interaction.response.defer(ephemeral=True)
    gdata = get_guild_backups_data(interaction.guild.id)
    gdata['counter'] += 1
    num = gdata['counter']

    backup = {
        'num': num,
        'host_id': interaction.user.id,
        'host_name': str(interaction.user),
        'opponents': opponents,
        'link': link,
        'status': 'open',
        'responders': [],
        'created_at': int(time.time()),
        'channel_id': interaction.channel_id
    }

    embed = build_backup_embed(interaction.guild, backup)
    content = f'{role.mention} • Нужна помощь на бэкап!' if role else '📢 Нужна помощь на бэкап!'
    allowed = discord.AllowedMentions(roles=True, users=True, everyone=False)

    msg = await interaction.channel.send(content=content, embed=embed, view=BackupView(), allowed_mentions=allowed)

    gdata['items'][str(msg.id)] = backup
    save_backups()

    await interaction.followup.send(
        f'✅ Создан **Backup #{num:04d}**!\nID сообщения: `{msg.id}`',
        ephemeral=True
    )


@bot.tree.command(name='backup_list', description='Показать все активные Backup-записи на сервере')
async def backup_list_cmd(interaction: discord.Interaction):
    gdata = get_guild_backups_data(interaction.guild.id)
    active = [b for b in gdata['items'].values() if b.get('status') == 'open']
    if not active:
        await interaction.response.send_message('ℹ️ Сейчас нет активных Backup-записей.', ephemeral=True)
        return

    lines = []
    for b in active[:15]:
        lines.append(f"• **#{b['num']:04d}** — <@{b['host_id']}> | {b.get('opponents', '—')[:60]}")
    embed = discord.Embed(
        title='🛡️ Активные Backup-записи',
        description='\n'.join(lines),
        color=discord.Color.blurple()
    )
    await interaction.response.send_message(embed=embed, ephemeral=True)


# =========================================================
# БАЗОВЫЕ КОМАНДЫ
# =========================================================

@bot.tree.command(name='ping', description='Проверить задержку бота')
async def ping(interaction: discord.Interaction):
    embed = discord.Embed(
        title='🏓 Понг!',
        description=f'Задержка бота: **{round(bot.latency * 1000)} ms**',
        color=discord.Color.blurple()
    )
    await interaction.response.send_message(embed=embed)


@bot.tree.command(name='hello', description='Поздороваться с ботом')
async def hello(interaction: discord.Interaction):
    await interaction.response.send_message(
        f'👋 Привет, {interaction.user.mention}! Готов наводить порядок!'
    )


@bot.tree.command(name='help', description='Показать список команд')
async def help_command(interaction: discord.Interaction):
    embed = discord.Embed(
        title='📋 Центр управления Sonic Terrible',
        description='Все команды работают через слэш `/`',
        color=discord.Color.blurple()
    )
    if bot.user:
        embed.set_author(name='Sonic Terrible • Помощь', icon_url=bot.user.display_avatar.url)
    embed.add_field(
        name='🛠️ Основные',
        value='`/ping` • задержка\n`/hello` • приветствие\n`/userinfo` • карточка участника\n`/serverinfo` • инфо о сервере',
        inline=False
    )
    embed.add_field(
        name='🔨 Модерация',
        value='`/report` • жалоба на участника\n`/ban` • бан\n`/unban` • разбан по ID\n`/kick` • кик (лимит 3/3)\n`/timeout` • тайм-аут\n`/voice_mute` • мут в войсе\n`/voice_unmute` • размут\n`/clear` • очистка чата\n`/slowmode` • медленный режим\n`/reset_kicks` • сбросить счётчик киков',
        inline=False
    )
    embed.add_field(
        name='⚠️ Предупреждения (варны)',
        value='`/warn` • выдать предупреждение\n`/warnings` • список варнов участника\n`/unwarn` • снять варн по номеру\n`/clear_warns` • снять все варны',
        inline=False
    )
    embed.add_field(
        name='🏷️ Роли (до 10 шт.)',
        value='`/set_preset_roles` • сохранить шаблон\n`/apply_preset` • применить шаблон\n`/set_roles` • выдать указанные роли\n`/clear_roles` • снять все роли',
        inline=False
    )
    embed.add_field(
        name='⚔️ Рейды и оповещения',
        value='`/announce` • объявление с пингом\n`/raid` • запись на рейд\n`/set_results_channel` • канал итогов\n`/raid_result` • результаты рейда\n`/linelist` • лайн-лист (q1–q50)\n`/active_check` • проверка активности\n`/active_check_finish` • завершить Active Check',
        inline=False
    )
    embed.add_field(
        name='🛡️ Team Help и анкеты',
        value='`/backup` • вызов помощи\n`/backup_list` • активные бэкапы\n`/anketa` • анкета вступления в клан',
        inline=False
    )
    embed.add_field(
        name='🪪 Ники',
        value='`/nick_setup` • настроить приписку\n`/nick_apply` • поставить приписку\n`/nick_reset` • сбросить ник\n`/nick_reset_all` • массовый сброс\n`/nick_sync` • обновить ники по роли\n`/nick_config` • настройки ников',
        inline=False
    )
    embed.add_field(
        name='📝 Логи и защита',
        value='`/set_logs` • канал логов\n`/disable_logs` • выключить логи\n`/post_rules` • опубликовать правила рейдов',
        inline=False
    )
    embed.set_footer(text='ST Guardian System • Анти-нюк активен')
    await interaction.response.send_message(embed=embed, ephemeral=True)


# =========================================================
# МОДЕРАЦИЯ
# =========================================================

@bot.tree.command(name='ban', description='Забанить участника на сервере')
@app_commands.default_permissions(ban_members=True)
@app_commands.describe(
    member='Кого баним',
    reason='Причина бана',
    delete_seconds='Удалить сообщения за N секунд (0-604800 = до 7 дней)'
)
async def ban(
    interaction: discord.Interaction,
    member: discord.Member,
    reason: str = 'Не указана',
    delete_seconds: app_commands.Range[int, 0, 604800] = 0
):
    await interaction.response.defer(ephemeral=True)
    try:
        await member.ban(reason=reason, delete_message_seconds=delete_seconds)
        embed = build_embed(
            title='🔨 Пользователь забанен',
            color=discord.Color.brand_red(),
            guild=interaction.guild,
            target=member,
            moderator=interaction.user,
            reason=reason,
            extra_fields=[
                ('🧹 Очистка сообщений', f'`{delete_seconds} сек.`', True),
                ('🛡️ Статус', '`Заблокирован доступ`', True)
            ]
        )
        await send_log(interaction.guild, embed)
        await check_anti_nuke(interaction.guild, interaction.user, 'BAN')

        await interaction.followup.send(
            embed=discord.Embed(
                title='✅ Готово',
                description=f'{member.mention} забанен.\nПричина: **{reason}**',
                color=discord.Color.green()
            ),
            ephemeral=True
        )
    except discord.Forbidden:
        await interaction.followup.send('❌ Не хватает прав или роль бота ниже роли цели.', ephemeral=True)
    except Exception as e:
        await interaction.followup.send(f'❌ Ошибка: {e}', ephemeral=True)


@bot.tree.command(name='unban', description='Разбанить пользователя по ID')
@app_commands.default_permissions(ban_members=True)
@app_commands.describe(user_id='ID пользователя (число)', reason='Причина разбана')
async def unban(
    interaction: discord.Interaction,
    user_id: str,
    reason: str = 'Причина не указана'
):
    await interaction.response.defer(ephemeral=True)
    try:
        uid = int(user_id)
    except ValueError:
        await interaction.followup.send('❌ ID должен состоять только из цифр.', ephemeral=True)
        return

    try:
        user = await bot.fetch_user(uid)
    except discord.NotFound:
        await interaction.followup.send('❌ Пользователь с таким ID не найден в Discord.', ephemeral=True)
        return

    is_banned = False
    async for entry in interaction.guild.bans():
        if entry.user.id == uid:
            is_banned = True
            break

    kick_key = get_kick_key(interaction.guild.id, uid)
    old_kicks = kick_counts.get(kick_key, 0)

    if not is_banned:
        kick_counts[kick_key] = 0
        save_json(KICK_COUNTER_FILE, kick_counts)
        embed = build_embed(
            title='🔓 Пользователь разбанен',
            color=discord.Color.gold(),
            guild=interaction.guild,
            target=user,
            moderator=interaction.user,
            reason=reason,
            extra_fields=[
                ('ℹ️ Статус', '`Пользователь уже не в бане`', False),
                ('🔄 Сброс счётчиков', 'Блокировка и счётчик киков сброшены. Новые нарушения проверяются по обычным правилам.', False),
                ('📊 Счётчик киков', f'`0/3` (было {old_kicks}/3)', True)
            ]
        )
        await send_log(interaction.guild, embed)
        await interaction.followup.send(
            embed=discord.Embed(
                title='⚠️ Пользователь уже не в бане',
                description=f'{user.mention} не находится в бане.\nСчётчик киков сброшен на `0/3`.',
                color=discord.Color.gold()
            ),
            ephemeral=True
        )
        return

    try:
        await interaction.guild.unban(user, reason=reason)
        kick_counts[kick_key] = 0
        save_json(KICK_COUNTER_FILE, kick_counts)

        embed = build_embed(
            title='🔓 Пользователь разбанен',
            color=discord.Color.gold(),
            guild=interaction.guild,
            target=user,
            moderator=interaction.user,
            reason=reason,
            extra_fields=[
                ('🔄 Сброс счётчиков', 'Блокировка и счётчик киков сброшены. Новые нарушения проверяются по обычным правилам.', False),
                ('📊 Счётчик киков', '`0/3` (сброшен)', True)
            ]
        )
        await send_log(interaction.guild, embed)
        await interaction.followup.send(
            embed=discord.Embed(
                title='✅ Пользователь разбанен',
                description=f'{user.mention} возвращён в игру.\nПричина: **{reason}**',
                color=discord.Color.green()
            ),
            ephemeral=True
        )
    except discord.Forbidden:
        await interaction.followup.send('❌ Не хватает прав для разбана.', ephemeral=True)
    except Exception as e:
        await interaction.followup.send(f'❌ Ошибка: {e}', ephemeral=True)


@bot.tree.command(name='kick', description='Кикнуть участника (счётчик 0/3)')
@app_commands.default_permissions(kick_members=True)
@app_commands.describe(member='Кого кикаем', reason='Причина кика')
async def kick(
    interaction: discord.Interaction,
    member: discord.Member,
    reason: str = 'Не указана'
):
    await interaction.response.defer(ephemeral=True)
    key = get_kick_key(interaction.guild.id, member.id)
    new_count = kick_counts.get(key, 0) + 1
    try:
        await member.kick(reason=reason)
        kick_counts[key] = new_count
        save_json(KICK_COUNTER_FILE, kick_counts)

        embed = build_embed(
            title='👢 Участник кикнут',
            color=discord.Color.orange(),
            guild=interaction.guild,
            target=member,
            moderator=interaction.user,
            reason=reason,
            extra_fields=[
                ('📊 Счётчик киков', f'`{new_count}/3`', True),
                ('⚠️ Лимит', 'При достижении 3/3 рекомендуется бан', True)
            ]
        )
        await send_log(interaction.guild, embed)
        await check_anti_nuke(interaction.guild, interaction.user, 'KICK')

        await interaction.followup.send(
            embed=discord.Embed(
                title='✅ Участник кикнут',
                description=f'{member.mention} выгнан.\nПричина: **{reason}**\nСчётчик киков: `{new_count}/3`',
                color=discord.Color.green()
            ),
            ephemeral=True
        )
    except discord.Forbidden:
        await interaction.followup.send('❌ Не хватает прав или роль бота ниже.', ephemeral=True)
    except Exception as e:
        await interaction.followup.send(f'❌ Ошибка: {e}', ephemeral=True)


@bot.tree.command(name='timeout', description='Замьютить участника во всех каналах (тайм-аут)')
@app_commands.default_permissions(moderate_members=True)
@app_commands.describe(
    member='Кого мутим',
    minutes='Длительность в минутах (1-40320)',
    reason='Причина'
)
async def timeout(
    interaction: discord.Interaction,
    member: discord.Member,
    minutes: app_commands.Range[int, 1, 40320],
    reason: str = 'Не указана'
):
    await interaction.response.defer(ephemeral=True)
    duration = datetime.timedelta(minutes=minutes)
    try:
        await member.timeout(duration, reason=reason)
        until_ts = int((datetime.datetime.now(datetime.timezone.utc) + duration).timestamp())
        embed = build_embed(
            title='⏳ Тайм-аут выдан',
            color=discord.Color.gold(),
            guild=interaction.guild,
            target=member,
            moderator=interaction.user,
            reason=reason,
            extra_fields=[
                ('⏱️ Длительность', f'`{minutes} мин.`', True),
                ('🕒 Закончится', f'<t:{until_ts}:R>', True)
            ]
        )
        await send_log(interaction.guild, embed)
        await interaction.followup.send(
            embed=discord.Embed(
                title='✅ Тайм-аут выдан',
                description=f'{member.mention} замьючен на **{minutes} мин.**',
                color=discord.Color.green()
            ),
            ephemeral=True
        )
    except discord.Forbidden:
        await interaction.followup.send('❌ Не хватает прав для тайм-аута.', ephemeral=True)
    except Exception as e:
        await interaction.followup.send(f'❌ Ошибка: {e}', ephemeral=True)


@bot.tree.command(name='voice_mute', description='Замьютить участника в голосовом канале')
@app_commands.default_permissions(mute_members=True)
@app_commands.describe(member='Кого мутим в войсе', reason='Причина')
async def voice_mute(
    interaction: discord.Interaction,
    member: discord.Member,
    reason: str = 'Не указана'
):
    await interaction.response.defer(ephemeral=True)
    if not member.voice or not member.voice.channel:
        await interaction.followup.send(f'❌ {member.mention} не находится в голосовом канале.', ephemeral=True)
        return
    try:
        await member.edit(mute=True, reason=reason)
        embed = build_embed(
            title='🔇 Мут в голосовом канале',
            color=discord.Color.purple(),
            guild=interaction.guild,
            target=member,
            moderator=interaction.user,
            reason=reason,
            extra_fields=[
                ('🔊 Голосовой канал', member.voice.channel.mention if member.voice.channel else '—', True)
            ]
        )
        await send_log(interaction.guild, embed)
        await interaction.followup.send(f'✅ {member.mention} замьючен в войсе.', ephemeral=True)
    except discord.Forbidden:
        await interaction.followup.send('❌ Не хватает прав для мьюта в войсе.', ephemeral=True)
    except Exception as e:
        await interaction.followup.send(f'❌ Ошибка: {e}', ephemeral=True)


@bot.tree.command(name='voice_unmute', description='Размьютить участника в голосовом канале')
@app_commands.default_permissions(mute_members=True)
@app_commands.describe(member='Кого размутить')
async def voice_unmute(interaction: discord.Interaction, member: discord.Member):
    await interaction.response.defer(ephemeral=True)
    try:
        await member.edit(mute=False)
        embed = build_embed(
            title='🔊 Размут в голосовом канале',
            color=discord.Color.teal(),
            guild=interaction.guild,
            target=member,
            moderator=interaction.user,
            reason='Снятие мьюта'
        )
        await send_log(interaction.guild, embed)
        await interaction.followup.send(f'✅ {member.mention} размьючен.', ephemeral=True)
    except discord.Forbidden:
        await interaction.followup.send('❌ Не хватает прав для размьюта.', ephemeral=True)
    except Exception as e:
        await interaction.followup.send(f'❌ Ошибка: {e}', ephemeral=True)


@bot.tree.command(name='clear', description='Очистить указанное количество сообщений в канале')
@app_commands.default_permissions(manage_messages=True)
@app_commands.describe(amount='Сколько сообщений удалить (1-100)')
async def clear(
    interaction: discord.Interaction,
    amount: app_commands.Range[int, 1, 100]
):
    await interaction.response.defer(ephemeral=True)
    try:
        deleted = await interaction.channel.purge(limit=amount)
        embed = build_embed(
            title='🧹 Очистка сообщений',
            color=discord.Color.dark_gray(),
            guild=interaction.guild,
            moderator=interaction.user,
            reason='Массовое удаление',
            extra_fields=[
                ('📺 Канал', interaction.channel.mention, True),
                ('🗑️ Удалено', f'`{len(deleted)} сообщ.`', True)
            ]
        )
        await send_log(interaction.guild, embed)
        await interaction.followup.send(f'✅ Удалено **{len(deleted)}** сообщений.', ephemeral=True)
    except discord.Forbidden:
        await interaction.followup.send('❌ Не хватает прав для удаления сообщений.', ephemeral=True)
    except Exception as e:
        await interaction.followup.send(f'❌ Ошибка: {e}', ephemeral=True)


@bot.tree.command(name='slowmode', description='Установить медленный режим в канале')
@app_commands.default_permissions(manage_channels=True)
@app_commands.describe(seconds='Задержка в секундах (0 — отключить)')
async def slowmode(
    interaction: discord.Interaction,
    seconds: app_commands.Range[int, 0, 21600]
):
    await interaction.response.defer(ephemeral=True)
    try:
        await interaction.channel.edit(slowmode_delay=seconds)
        embed = build_embed(
            title='🐢 Медленный режим',
            color=discord.Color.blue(),
            guild=interaction.guild,
            moderator=interaction.user,
            reason='Настройка канала',
            extra_fields=[
                ('📺 Канал', interaction.channel.mention, True),
                ('⏱️ Задержка', f'`{seconds} сек.`' if seconds else '`Выключен`', True)
            ]
        )
        await send_log(interaction.guild, embed)
        text = '✅ Медленный режим отключён.' if seconds == 0 else f'✅ Медленный режим: **{seconds} сек.**'
        await interaction.followup.send(text, ephemeral=True)
    except discord.Forbidden:
        await interaction.followup.send('❌ Не хватает прав для настройки канала.', ephemeral=True)
    except Exception as e:
        await interaction.followup.send(f'❌ Ошибка: {e}', ephemeral=True)


@bot.tree.command(name='reset_kicks', description='Сбросить счётчик киков участника')
@app_commands.default_permissions(kick_members=True)
@app_commands.describe(member='Кому сбросить счётчик киков')
async def reset_kicks(interaction: discord.Interaction, member: discord.Member):
    key = get_kick_key(interaction.guild.id, member.id)
    old = kick_counts.get(key, 0)
    kick_counts[key] = 0
    save_json(KICK_COUNTER_FILE, kick_counts)
    await interaction.response.send_message(
        f'✅ Счётчик киков для {member.mention} сброшен: `{old}/3` → `0/3`',
        ephemeral=True
    )


# =========================================================
# ВАРНЫ (/warn, /warnings, /unwarn, /clear_warns)
# =========================================================

@bot.tree.command(name='warn', description='Выдать предупреждение участнику')
@app_commands.default_permissions(moderate_members=True)
@app_commands.describe(member='Кому выдать предупреждение', reason='Причина предупреждения')
async def warn(
    interaction: discord.Interaction,
    member: discord.Member,
    reason: str
):
    await interaction.response.defer(ephemeral=True)

    new_id, total = await apply_warn_to_member(interaction.guild, member, interaction.user, reason)

    dm_sent = False
    try:
        dm_embed = discord.Embed(
            title=f'⚠️ Вам выдано предупреждение на сервере {interaction.guild.name}',
            description='Пожалуйста, ознакомьтесь с причиной и соблюдайте правила сервера.',
            color=discord.Color.yellow(),
            timestamp=datetime.datetime.now(datetime.timezone.utc)
        )
        if interaction.guild.icon:
            dm_embed.set_thumbnail(url=interaction.guild.icon.url)
        dm_embed.add_field(name='📝 Причина', value=f'```{reason[:1000]}```', inline=False)
        dm_embed.add_field(name='🛡️ Модератор', value=str(interaction.user), inline=True)
        dm_embed.add_field(name='🔢 Номер варна', value=f'`#{new_id}`', inline=True)
        dm_embed.add_field(name='📊 Всего предупреждений', value=f'`{total}/3`', inline=True)
        if total >= 3:
            dm_embed.add_field(
                name='🚨 Внимание',
                value='У вас достигнут лимит предупреждений (3/3). Возможен бан или длительный тайм-аут!',
                inline=False
            )
        dm_embed.set_footer(text=f'{interaction.guild.name} • ST Guardian')
        await member.send(embed=dm_embed)
        dm_sent = True
    except Exception:
        dm_sent = False

    if not dm_sent:
        try:
            fallback = discord.Embed(
                title='⚠️ Участнику выдано предупреждение',
                description=f'{member.mention}, у вас закрыты личные сообщения, поэтому уведомление отправлено сюда.',
                color=discord.Color.yellow()
            )
            fallback.add_field(name='📝 Причина', value=reason[:1000], inline=False)
            fallback.add_field(name='📊 Всего предупреждений', value=f'{total}/3', inline=True)
            await interaction.channel.send(embed=fallback)
        except Exception:
            pass

    extra = [
        ('🔢 Номер варна', f'`#{new_id}`', True),
        ('📊 Счётчик варнов', f'`{total}/3`', True),
        ('📬 ЛС участнику', '`Доставлено`' if dm_sent else '`Закрыты (упомянут в чате)`', True)
    ]
    if total >= 3:
        extra.append(('🚨 Лимит', 'Достигнут порог `3/3` — рекомендуется бан/тайм-аут!', False))

    log_embed = build_embed(
        title='⚠️ Участнику выдано предупреждение',
        color=discord.Color.yellow(),
        guild=interaction.guild,
        target=member,
        moderator=interaction.user,
        reason=reason,
        extra_fields=extra
    )
    await send_log(interaction.guild, log_embed)

    await interaction.followup.send(
        embed=discord.Embed(
            title='✅ Предупреждение выдано',
            description=(
                f'{member.mention} получил **#{new_id}** предупреждение.\n'
                f'Причина: **{reason}**\n'
                f'Всего: `{total}/3`\n'
                f'ЛС участнику: {"отправлено ✅" if dm_sent else "закрыты ❌ (упомянут в чате)"}'
            ),
            color=discord.Color.green()
        ),
        ephemeral=True
    )


@bot.tree.command(name='warnings', description='Показать все предупреждения участника')
@app_commands.default_permissions(moderate_members=True)
@app_commands.describe(member='Чьи предупреждения показать')
async def warnings_cmd(interaction: discord.Interaction, member: discord.Member):
    warns = get_warns(interaction.guild.id, member.id)
    total = len(warns)

    embed = discord.Embed(
        title=f'📋 Предупреждения • {member.display_name}',
        color=discord.Color.yellow() if total else discord.Color.green(),
        timestamp=datetime.datetime.now(datetime.timezone.utc)
    )
    embed.set_thumbnail(url=member.display_avatar.url)
    embed.add_field(name='👤 Участник', value=f'{member.mention}\n`{member.id}`', inline=True)
    embed.add_field(name='📊 Счётчик', value=f'`{total}/3`', inline=True)

    if not warns:
        embed.description = '✅ У этого участника нет предупреждений.'
    else:
        lines = []
        for w in warns:
            ts = w.get('timestamp', 0)
            lines.append(
                f'**#{w.get("id", "?")}** • <t:{ts}:R>\n'
                f'Причина: `{w.get("reason", "Не указана")[:200]}`\n'
                f'Модератор: {w.get("moderator_name", "Неизвестно")}'
            )
        embed.description = '\n\n'.join(lines[:15])
        if total > 15:
            embed.description += f'\n\n...и ещё {total - 15} шт.'

    embed.set_footer(text=f'{interaction.guild.name} • ST Guardian')
    await interaction.response.send_message(embed=embed, ephemeral=True)


@bot.tree.command(name='unwarn', description='Снять одно предупреждение по его номеру')
@app_commands.default_permissions(moderate_members=True)
@app_commands.describe(
    member='С кого снять предупреждение',
    warning_id='Номер предупреждения (#1, #2 и т.д.)',
    reason='Причина снятия'
)
async def unwarn(
    interaction: discord.Interaction,
    member: discord.Member,
    warning_id: app_commands.Range[int, 1, 9999],
    reason: str = 'Причина не указана'
):
    await interaction.response.defer(ephemeral=True)
    warns = get_warns(interaction.guild.id, member.id)
    target_w = next((w for w in warns if w.get('id') == warning_id), None)

    if target_w is None:
        await interaction.followup.send(
            f'❌ У {member.mention} нет предупреждения с номером `#{warning_id}`.',
            ephemeral=True
        )
        return

    warns.remove(target_w)
    set_warns(interaction.guild.id, member.id, warns)
    total = len(warns)

    dm_sent = False
    try:
        dm_embed = discord.Embed(
            title=f'🔓 Предупреждение снято на сервере {interaction.guild.name}',
            description=f'С вас снято предупреждение **#{warning_id}**.',
            color=discord.Color.green(),
            timestamp=datetime.datetime.now(datetime.timezone.utc)
        )
        dm_embed.add_field(name='🛡️ Модератор', value=str(interaction.user), inline=True)
        dm_embed.add_field(name='📝 Причина снятия', value=reason[:1000], inline=False)
        dm_embed.add_field(name='📊 Осталось варнов', value=f'`{total}/3`', inline=True)
        await member.send(embed=dm_embed)
        dm_sent = True
    except Exception:
        dm_sent = False

    log_embed = build_embed(
        title='🔓 Предупреждение снято',
        color=discord.Color.green(),
        guild=interaction.guild,
        target=member,
        moderator=interaction.user,
        reason=reason,
        extra_fields=[
            ('🔢 Снятый варн', f'`#{warning_id}`', True),
            ('📊 Осталось варнов', f'`{total}/3`', True),
            ('📬 ЛС участнику', '`Доставлено`' if dm_sent else '`Закрыты`', True),
            ('📝 Бывшая причина', f'```{target_w.get("reason", "Не указана")[:500]}```', False)
        ]
    )
    await send_log(interaction.guild, log_embed)

    await interaction.followup.send(
        f'✅ Предупреждение `#{warning_id}` снято с {member.mention}.\nОсталось варнов: `{total}/3`',
        ephemeral=True
    )


@bot.tree.command(name='clear_warns', description='Снять все предупреждения с участника')
@app_commands.default_permissions(moderate_members=True)
@app_commands.describe(member='Кому сбросить все предупреждения', reason='Причина сброса')
async def clear_warns(
    interaction: discord.Interaction,
    member: discord.Member,
    reason: str = 'Причина не указана'
):
    await interaction.response.defer(ephemeral=True)
    warns = get_warns(interaction.guild.id, member.id)
    if not warns:
        await interaction.followup.send(f'ℹ️ У {member.mention} и так нет предупреждений.', ephemeral=True)
        return

    count = len(warns)
    set_warns(interaction.guild.id, member.id, [])

    dm_sent = False
    try:
        dm_embed = discord.Embed(
            title=f'🧹 Все предупреждения сняты на сервере {interaction.guild.name}',
            description=f'С вас снято предупреждений: **{count}**',
            color=discord.Color.teal(),
            timestamp=datetime.datetime.now(datetime.timezone.utc)
        )
        dm_embed.add_field(name='🛡️ Модератор', value=str(interaction.user), inline=True)
        dm_embed.add_field(name='📝 Причина', value=reason[:1000], inline=False)
        await member.send(embed=dm_embed)
        dm_sent = True
    except Exception:
        dm_sent = False

    log_embed = build_embed(
        title='🧹 Все предупреждения сняты',
        color=discord.Color.teal(),
        guild=interaction.guild,
        target=member,
        moderator=interaction.user,
        reason=reason,
        extra_fields=[
            ('🗑️ Снято варнов', f'`{count} шт.`', True),
            ('📊 Счётчик', '`0/3`', True),
            ('📬 ЛС участнику', '`Доставлено`' if dm_sent else '`Закрыты`', True)
        ]
    )
    await send_log(interaction.guild, log_embed)

    await interaction.followup.send(
        f'✅ С {member.mention} снято **{count}** предупреждений. Счётчик: `0/3`',
        ephemeral=True
    )


# =========================================================
# ЖАЛОБЫ (/report)
# =========================================================

class ReportView(discord.ui.View):
    def __init__(self, target: discord.Member, reporter: discord.abc.User, reason: str):
        super().__init__(timeout=None)
        self.target = target
        self.reporter = reporter
        self.reason = reason

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if not interaction.user.guild_permissions.moderate_members:
            await interaction.response.send_message(
                '❌ Только модераторы могут обрабатывать жалобы.',
                ephemeral=True
            )
            return False
        return True

    @discord.ui.button(label='Варн', emoji='⚠️', style=discord.ButtonStyle.blurple)
    async def btn_warn(self, interaction: discord.Interaction, button: discord.ui.Button):
        new_id, total = await apply_warn_to_member(
            interaction.guild,
            self.target,
            interaction.user,
            f'Жалоба от {self.reporter}: {self.reason}'
        )

        log_embed = build_embed(
            title='⚠️ Варн по жалобе',
            color=discord.Color.yellow(),
            guild=interaction.guild,
            target=self.target,
            moderator=interaction.user,
            reason=f'Жалоба от {self.reporter}: {self.reason}',
            extra_fields=[
                ('🔢 Номер варна', f'`#{new_id}`', True),
                ('📊 Счётчик варнов', f'`{total}/3`', True)
            ]
        )
        await send_log(interaction.guild, log_embed)

        for child in self.children:
            child.disabled = True
        await interaction.response.send_message(
            f'✅ {self.target.mention} выдан варн `#{new_id}` по жалобе.',
            ephemeral=True
        )
        await interaction.message.edit(view=self)

    @discord.ui.button(label='Мут 10 мин', emoji='⏳', style=discord.ButtonStyle.gray)
    async def btn_timeout(self, interaction: discord.Interaction, button: discord.ui.Button):
        try:
            duration = datetime.timedelta(minutes=10)
            await self.target.timeout(duration, reason=f'Жалоба от {self.reporter}: {self.reason}')
            log_embed = build_embed(
                title='⏳ Тайм-аут по жалобе',
                color=discord.Color.gold(),
                guild=interaction.guild,
                target=self.target,
                moderator=interaction.user,
                reason=f'Жалоба от {self.reporter}: {self.reason}',
                extra_fields=[
                    ('⏱️ Длительность', '`10 мин.`', True)
                ]
            )
            await send_log(interaction.guild, log_embed)
            for child in self.children:
                child.disabled = True
            await interaction.response.send_message(
                f'✅ {self.target.mention} получил тайм-аут на 10 минут.',
                ephemeral=True
            )
            await interaction.message.edit(view=self)
        except discord.Forbidden:
            await interaction.response.send_message(
                '❌ Не хватает прав или роль бота ниже роли нарушителя.',
                ephemeral=True
            )
        except Exception as e:
            await interaction.response.send_message(f'❌ Ошибка: {e}', ephemeral=True)

    @discord.ui.button(label='Отклонить', emoji='❌', style=discord.ButtonStyle.red)
    async def btn_reject(self, interaction: discord.Interaction, button: discord.ui.Button):
        for child in self.children:
            child.disabled = True
        await interaction.response.send_message('❌ Жалоба отклонена.', ephemeral=True)
        await interaction.message.edit(view=self)


@bot.tree.command(name='report', description='Пожаловаться модераторам на участника')
@app_commands.describe(
    member='На кого жалуемся',
    reason='Что именно нарушил участник',
    proof='Ссылка на доказательство или описание (необязательно)'
)
async def report(
    interaction: discord.Interaction,
    member: discord.Member,
    reason: str,
    proof: str = 'Не приложено'
):
    await interaction.response.defer(ephemeral=True)

    if member.id == interaction.user.id:
        await interaction.followup.send('❌ Нельзя пожаловаться на самого себя.', ephemeral=True)
        return
    if member.bot:
        await interaction.followup.send('❌ Нельзя пожаловаться на бота.', ephemeral=True)
        return

    embed = discord.Embed(
        title='🚨 Новая жалоба на участника',
        color=discord.Color.orange(),
        timestamp=datetime.datetime.now(datetime.timezone.utc)
    )
    if bot.user:
        embed.set_author(
            name='Sonic Terrible • Жалобы',
            icon_url=bot.user.display_avatar.url
        )
    footer_icon = interaction.guild.icon.url if interaction.guild.icon else None
    embed.set_footer(text=f'{interaction.guild.name} • ST Guardian', icon_url=footer_icon)
    embed.set_thumbnail(url=member.display_avatar.url)

    embed.add_field(name='📢 Заявитель', value=f'{interaction.user.mention}\n`{interaction.user.id}`', inline=True)
    embed.add_field(name='👤 Нарушитель', value=f'{member.mention}\n`{member.id}`', inline=True)
    embed.add_field(name='📺 Канал', value=interaction.channel.mention, inline=True)
    embed.add_field(name='📝 Причина', value=f'```{reason[:1000]}```', inline=False)
    embed.add_field(name='📎 Доказательство', value=f'```{proof[:1000]}```', inline=False)

    channel_id = log_config.get(str(interaction.guild.id))
    sent_to_logs = False

    if channel_id:
        channel = interaction.guild.get_channel(int(channel_id))
        if channel is None:
            try:
                channel = await interaction.guild.fetch_channel(int(channel_id))
            except Exception:
                channel = None
        if channel:
            try:
                await channel.send(
                    embed=embed,
                    view=ReportView(member, interaction.user, reason)
                )
                sent_to_logs = True
            except Exception as e:
                print(f'Ошибка отправки жалобы в лог: {e}')

    if not sent_to_logs:
        await interaction.followup.send(
            '⚠️ Жалоба принята, но канал логов не настроен или недоступен. Сообщите администрации вручную.',
            ephemeral=True
        )
        return

    await interaction.followup.send(
        '✅ Жалоба отправлена модераторам. Спасибо за помощь!',
        ephemeral=True
    )


# =========================================================
# ИНФОРМАЦИЯ (/userinfo, /serverinfo)
# =========================================================

@bot.tree.command(name='userinfo', description='Показать информацию о пользователе')
@app_commands.describe(member='О ком показать информацию')
async def userinfo(interaction: discord.Interaction, member: discord.Member):
    key = get_kick_key(interaction.guild.id, member.id)
    kicks = kick_counts.get(key, 0)
    warns = len(get_warns(interaction.guild.id, member.id))

    embed = discord.Embed(
        title=f'👤 Карточка участника • {member.display_name}',
        color=member.top_role.color if member.top_role.color.value else discord.Color.blurple(),
        timestamp=datetime.datetime.now(datetime.timezone.utc)
    )
    embed.set_thumbnail(url=member.display_avatar.url)
    embed.add_field(name='🆔 ID', value=f'`{member.id}`', inline=True)
    embed.add_field(name='🤖 Бот', value='Да' if member.bot else 'Нет', inline=True)
    embed.add_field(name='📊 Кики', value=f'`{kicks}/3`', inline=True)
    embed.add_field(name='⚠️ Варны', value=f'`{warns}/3`', inline=True)
    embed.add_field(name='📅 Аккаунт создан', value=discord.utils.format_dt(member.created_at, 'F'), inline=False)
    embed.add_field(
        name='📥 Присоединился',
        value=discord.utils.format_dt(member.joined_at, 'F') if member.joined_at else 'Неизвестно',
        inline=False
    )
    roles = [r.mention for r in member.roles if r != interaction.guild.default_role]
    embed.add_field(name='🏷️ Роли', value=' '.join(roles) if roles else 'Нет ролей', inline=False)
    embed.set_footer(text=f'{interaction.guild.name} • ST Guardian')
    await interaction.response.send_message(embed=embed)


@bot.tree.command(name='serverinfo', description='Показать информацию о сервере')
async def serverinfo(interaction: discord.Interaction):
    guild = interaction.guild
    embed = discord.Embed(
        title=f'🏰 Информация о сервере • {guild.name}',
        color=discord.Color.green(),
        timestamp=datetime.datetime.now(datetime.timezone.utc)
    )
    if guild.icon:
        embed.set_thumbnail(url=guild.icon.url)
    embed.add_field(name='👥 Участников', value=f'`{guild.member_count}`', inline=True)
    embed.add_field(name='👑 Владелец', value=guild.owner.mention if guild.owner else 'Неизвестно', inline=True)
    embed.add_field(name='📅 Создан', value=discord.utils.format_dt(guild.created_at, 'D'), inline=True)
    embed.add_field(name='📺 Каналов', value=f'`{len(guild.channels)}`', inline=True)
    embed.add_field(name='🏷️ Ролей', value=f'`{len(guild.roles)}`', inline=True)
    embed.add_field(name='😀 Эмодзи', value=f'`{len(guild.emojis)}`', inline=True)
    embed.set_footer(text='ST Guardian System')
    await interaction.response.send_message(embed=embed)


# =========================================================
# ПРАВИЛА РЕЙДОВ (Components V2)
# =========================================================

@bot.tree.command(name='post_rules', description='Опубликовать правила рейдов красивой плашкой (только админы)')
@app_commands.default_permissions(manage_guild=True)
async def post_rules_cmd(interaction: discord.Interaction):
    await interaction.response.defer(ephemeral=True)
    rules_text = (
        "⚔️ **ПРАВИЛА РЕЙДОВ И СБОРОВ | Sonic Terrible (ST)**\n\n"
        "Каждый участник, записывающийся на рейд, обязан соблюдать правила ниже.\n\n"
        "**1. АФК у противника — АВТО-ВИН**\n"
        "• Если противоположная сторона стоит АФК, не сопротивляется или уходит в пассив, рейд автоматически засчитывается как победа (`WIN`).\n"
        "• Факт АФК фиксируется скриншотом/записью и публикуется в `#raid-results` с пометкой в описании.\n"
        "• Искусственно тянуть время или фармить АФК-противника ради лишней статистики запрещено — бой завершается, результат фиксируется.\n\n"
        "**2. Лив без уважительной причины — ВАРН**\n"
        "• Самовольный выход из рейда, голосового канала или слив с боя до его окончания без причины = **предупреждение**.\n"
        "• Уважительные причины: резкий сбой интернета/пинга, вылет Roblox, экстренная ситуация в реальной жизни или заранее согласованный уход с овнером или администрацией.\n"
        "• Если нужно отойти — предупреди и дождись замены из резерва (или сам найди замену на свой лайн).\n\n"
        "**3. Запись и лайн-лист**\n"
        "• Запись только через кнопку «Изменить лайн»: 1 слот = 1 человек + актуальный Roblox-ник.\n"
        "• Запрещены мультислоты и запись чужих игроков без согласия.\n"
        "• Не записался / не встал на лайн к старту — автоматически пропуск.\n\n"
        "**4. Сбор и явка**\n"
        "• Заход в голосовой канал к началу рейда (если не можете смотрите пункт 5 в правилах).\n"
        "• Обязательно ставить ✅ на **Active Check**. Кто не отметился — санкции по решению стаффа.\n\n"
        "**5. Итоги рейда**\n"
        "• После боя овнер публикует карточку: `ALLIANCE`, `ENEMIES`, `STATUS`, `MVP`, `MVP's LINE` + скриншот.\n"
        "• В `MVP's` и `MVP's LINE` попадают те, кто реально отыграл и внёс вклад в рейд.\n"
        "• Нахождение в голосовом канале — рекомендуется для координации. Если нет возможности сидеть в войсе (телефон/нет микрофона/тех. причины), достаточно предупредить всех заранее — право на MVP сохраняется.\n"
        "• Спорные ситуации (лив, АФК, замена) фиксируются в логах модерации.\n\n"
        "**6. Запрещено на рейдах**\n"
        "• Тимминг и помощь врагу, саботаж клана.\n"
        "• Токсичность, оскорбления союзников и разжигание конфликтов в голосовом чате.\n"
        "• Ложные жалобы (`/report`) и спам в служебных каналах.\n\n"
        "**8. Правила клипов**\n"
        "• При клипах старайтесь записывать пинг из Performance Stats.\n"
        "• Качество должно быть минимум от 30 FPS и с разрешением: 1280x720, 1920x1080 и по возрастающей.\n"
        "• **ВАЖНО ЗАПИСЫВАТЬ:** снайп типов, блэк флэш в файте 1в1, тупые каунтеры противников, убийства и токсичность.\n\n"
        "**Нарушение правил ведёт к варнам (`3/3` → бан), тайм-ауту, кику или исключению из состава рейдов.**"
    )

    try:
        if hasattr(discord.ui, 'LayoutView') and hasattr(discord.ui, 'Container'):
            view = discord.ui.LayoutView(timeout=None)
            container = discord.ui.Container(accent_colour=discord.Colour(0xE53935))
            container.add_item(discord.ui.TextDisplay(rules_text))
            view.add_item(container)
            await interaction.channel.send(view=view)
        else:
            await interaction.channel.send(rules_text)
        await interaction.followup.send('✅ Правила рейдов опубликованы.', ephemeral=True)
    except Exception as e:
        await interaction.followup.send(f'❌ Ошибка отправки: {e}', ephemeral=True)


# =========================================================
# ПОСТОЯННЫЕ VIEW И ЗАПУСК БОТА
# =========================================================

bot.add_view(LineListView())
bot.add_view(BackupView())
bot.add_view(AnketaCopyView())

bot.run('Сюда_токен')