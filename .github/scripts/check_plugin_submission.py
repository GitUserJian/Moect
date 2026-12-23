"""Read Issue Form data and bounded files from a public commit. Never run contributor code."""
import json
import os
import re
import sys
from http.client import HTTPException
from pathlib import Path
from urllib.request import HTTPRedirectHandler, build_opener

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'core'))
from plugin_spec import MAX_LICENSE, MAX_THEME, validate_id, validate_license, validate_theme, validate_version

FIELDS = ('插件类型', '插件 ID', '版本号', '源码仓库', '提交 SHA', '许可证', '兼容系统', '功能说明', '数据访问与联网', '投稿确认')
CONSENT = '我有权提交此版本并允许按上述许可证分发，投稿内容已脱敏。'
PLATFORMS = {'Windows', 'macOS', 'Linux'}
REPO = re.compile(r'https://github\.com/([a-zA-Z0-9][a-zA-Z0-9-]{0,38}/[a-zA-Z0-9_.-]{1,100})/?')


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        raise ValueError('读取文件时发生重定向，请填写仓库的当前地址。')


def fetch(path, limit):
    try:
        url = 'https://raw.githubusercontent.com/' + path
        with build_opener(NoRedirect).open(url, timeout=10) as response:
            return response.read(limit + 1)
    except (OSError, HTTPException):
        raise ValueError('请检查仓库是否公开、提交 SHA 是否正确，以及该提交根目录下是否有 plugin.json 和 LICENSE。') from None


def check(body, read=fetch):
    parts = re.split(r'^### (.+)$', body.replace('\r\n', '\n').strip(), flags=re.M)
    if parts[0] or tuple(parts[1::2]) != FIELDS:
        raise ValueError('请使用插件投稿表单，保留原有的三级标题和顺序，正文中不要再添加三级标题。')
    values = [part.strip() for part in parts[2::2]]
    if any(not value or value == '_No response_' for value in values):
        raise ValueError('请完整填写投稿表单。')
    kind, key, number, repo, sha, license_name, systems, features, access, consent = values
    validate_id(key)
    validate_version(number)
    match = REPO.fullmatch(repo)
    if not match or match[1].split('/')[0].endswith('-') or match[1].split('/')[1] in ('.', '..') or repo.rstrip('/').endswith('.git'):
        raise ValueError('请填写仓库首页地址，格式为 https://github.com/owner/repo。')
    if not re.fullmatch('[0-9a-fA-F]{40}', sha):
        raise ValueError('请复制完整的 40 位提交 SHA。')
    if len(license_name) > 100 or not license_name.isprintable():
        raise ValueError('请填写许可证名称，最多 100 个字符。')
    platforms = {s.strip() for s in systems.split(',')}
    if not platforms <= PLATFORMS:
        raise ValueError('兼容系统请从 Windows、macOS、Linux 中选择。')
    if len(features) < 5:
        raise ValueError('请详细说明插件用途和使用方式。')
    if consent not in ('- [x] ' + CONSENT, '- [X] ' + CONSENT):
        raise ValueError('请确认有权分发并已脱敏。')
    if kind in ('功能类型', '其他类型（需接口评审）'):
        return '表单字段检查通过，所需接口和数据权限待人工评审。'
    if kind != '配色主题' or platforms != PLATFORMS or access != '无':
        raise ValueError('配色主题请选择全部三个系统，数据访问与联网填“无”。其他能力请选择「功能类型」。')
    prefix = f'{match[1]}/{sha.lower()}/'
    theme = validate_theme(read(prefix + 'plugin.json', MAX_THEME))
    if (theme['id'], theme['version']) != (key, number):
        raise ValueError('插件 ID 或版本号与该提交的 plugin.json 不一致。')
    validate_license(read(prefix + 'LICENSE', MAX_LICENSE))
    return '表单、主题配置和许可证文件格式检查通过，仍需人工审核源码及分发许可。'


def self_test():
    from test_plugin_submission import SubmissionTests
    import unittest
    result = unittest.TextTestRunner().run(unittest.defaultTestLoader.loadTestsFromTestCase(SubmissionTests))
    if not result.wasSuccessful():
        raise ValueError('投稿自测未通过，请查看工作流日志。')
    return '模拟投稿检查通过。'


def main():
    try:
        if os.environ['GITHUB_EVENT_NAME'] in ('workflow_dispatch', 'push'):
            message = self_test()
        else:
            event = json.loads(Path(os.environ['GITHUB_EVENT_PATH']).read_text(encoding='utf-8'))
            message = check(event['issue']['body'] or '')
        code = 0
    except ValueError as error:
        message = f'检查未通过。{error} 修改原 Issue 后将重新检查。'
        code = 1
    print(message)
    with open(os.environ['GITHUB_STEP_SUMMARY'], 'a', encoding='utf-8') as out:
        out.write('### 插件投稿检查\n\n' + message + '\n')
    return code


if __name__ == '__main__':
    raise SystemExit(main())
