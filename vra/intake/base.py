"""Provider 接口。方案 §4.3。"""


class VideoProvider:
    name = "base"

    def can_handle(self, url: str) -> bool:
        raise NotImplementedError

    def resolve(self, url: str) -> str:
        """短链接跳转等，返回最终 URL。不做下载。"""
        return url

    def get_metadata(self, url: str) -> dict:
        return {}

    def fetch(self, url: str, output_dir: str) -> str:
        """合规获取视频文件，返回本地路径。不允许绕过登录/DRM。"""
        raise NotImplementedError