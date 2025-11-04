from django.db import migrations, models
from django.utils.text import slugify

def gen_slug(apps, schema_editor):
    ChatThread = apps.get_model('workflow', 'ChatThread')
    User = apps.get_model('auth', 'User')  # 使用内置 User（你的项目如自定义了 User，Django 会映射）
    db = schema_editor.connection.alias

    seen = set()
    for th in ChatThread.objects.using(db).all().order_by('id'):
        # 1) 先给每条记录算一个 base
        if th.kind == 'dm':
            # 取参与者用户名（按字典序保证幂等/稳定）
            # 如是自定义用户表，也可改成 ['username'] 字段
            usernames = list(th.participants.order_by('username').values_list('username', flat=True))
            if len(usernames) >= 2:
                base = f"dm-{(usernames[0] or '').lower()}-{(usernames[1] or '').lower()}"
            else:
                base = f"dm-{th.id}"
        elif th.kind == 'dept':
            base = f"dept-{th.dept_id or th.id}"
        elif th.kind == 'public':
            base = (th.title or 'general')
        else:
            base = th.title or f"{th.kind}-{th.id}"

        slug = slugify(base)[:150] or f"{th.kind}-{th.id}"

        # 2) 确保唯一：如已存在则追加 -2/-3…
        uniq = slug
        i = 2
        while uniq in seen or ChatThread.objects.using(db).filter(slug=uniq).exclude(pk=th.pk).exists():
            uniq = f"{slug}-{i}"
            i += 1

        th.slug = uniq
        th.save(update_fields=['slug'])
        seen.add(uniq)

def noop(apps, schema_editor):
    pass

class Migration(migrations.Migration):

    dependencies = [
        ('workflow', '0037_add_slug_nullable'),  # ← 把这里改成上一步生成的迁移文件名
    ]

    operations = [
        migrations.RunPython(gen_slug, reverse_code=noop),
    ]
