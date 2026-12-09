"""Provider 注册表。新平台加一行即可，不改核心层。"""

from .providers import BilibiliProvider, DouyinProvider, GenericProvider

_PROVIDERS = [DouyinProvider(), BilibiliProvider(), GenericProvider()]


def register(provider):
    _PROVIDERS.insert(0, provider)


def find_provider(url):
    for p in _PROVIDERS:
        if p.can_handle(url):
            return p
    return None


def all_providers():
    return list(_PROVIDERS)