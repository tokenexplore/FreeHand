# 中文导读｜用户图片预算：读取并准备用户附带的图片，限制单图和整次提交的大小。
# 主流程：读取附件字节 → 验证图片 → 按预算处理尺寸与编码 → 交给消息构造逻辑。
# 设计原因：用户附件预算独立于文件预览和工具输出，避免一个入口的限制意外改变另一个入口的行为。
"""Budgets for user-attached images, separate from file previews and model tool output."""
# 延后求值类型注解：注解先作为字符串保存，避免导入时解析尚未定义的类型；也支持运行时的 Python 3.9 边界。
# 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
from __future__ import annotations

from io import BytesIO
from pathlib import Path
from typing import Any

from freehand.runtime.agent import image_mime

# INPUT_MAX：输入最大常量，集中定义以保持各处使用一致；此处设为 20000000。
INPUT_MAX = 20_000_000
# IMAGES_MAX：图片最大常量，集中定义以保持各处使用一致；此处设为 8。
IMAGES_MAX = 8
# Eight base64 attachments must still fit in the 64 MB message envelope, with room for text.
# OUTPUT_MAX：输出最大常量，集中定义以保持各处使用一致；此处设为 4000000。
OUTPUT_MAX = 4_000_000
# OUTPUT_MIN：输出最小常量，集中定义以保持各处使用一致；此处设为 1024。
OUTPUT_MIN = 1024


# budget：预算；封装用户图片预算中的这一处理环节。
# 参数 cfg：运行配置。
def budget(cfg: dict[str, Any]) -> int:
    """A session may need a smaller copy for its model or gateway."""
    # limit：本次操作上限；此处设为 从 cfg 读取键 文本 'image_max_bytes'，缺失时得到 None。
    limit = cfg.get("image_max_bytes")
    # 将 按 type(limit) 是同一对象 int 且 limit 大于 0 选择两个候选值之一 返回给调用方；本函数到此结束。
    return min(limit, OUTPUT_MAX) if type(limit) is int and limit > 0 else OUTPUT_MAX


# read：读取；封装用户图片预算中的这一处理环节。
# 参数 path：文件或资源路径。
def read(path: Path) -> bytes:
    # 进入受管理区域：调用 path.open（文本 'rb'） 得到的结果；退出时由上下文管理器收尾。
    # 区域变量 f：当前文件句柄或回调。
    with path.open("rb") as f:
        # 将 调用 f.read（由 INPUT_MAX + 1 计算得到的值） 得到的结果 返回给调用方；本函数到此结束。
        return f.read(INPUT_MAX + 1)


# prepare：准备；封装用户图片预算中的这一处理环节。
# 参数 data：本次读写的数据。
# 参数 limit：本次操作上限。
def prepare(data: bytes, limit: int) -> bytes:
    """Terminal equivalent of the browser canvas path. Never re-encode a fitting attachment."""
    # 分支条件：计算长度（data） 大于 INPUT_MAX。
    if len(data) > INPUT_MAX:
        # 抛出 调用 ValueError（文本 'too large · limit 20 MB'） 得到的结果，让上层按错误路径处理。
        raise ValueError("too large · limit 20 MB")
    # mime：内容的媒体类型；此处设为 调用 image_mime（data） 得到的结果。
    mime = image_mime(data)
    # 分支条件：mime 不成立。
    if not mime:
        # 抛出 调用 ValueError（文本 'not a valid image'） 得到的结果，让上层按错误路径处理。
        raise ValueError("not a valid image")
    # 分支条件：计算长度（data） 不大于 limit。
    if len(data) <= limit:
        # 将 data 返回给调用方；本函数到此结束。
        return data
    # 分支条件：limit 小于 OUTPUT_MIN。
    if limit < OUTPUT_MIN:
        # 抛出 调用 ValueError（文本 'too large'） 得到的结果，让上层按错误路径处理。
        raise ValueError("too large")

    # Only the terminal needs a decoder, and only for an oversized paste or file.
    # 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
    from PIL import Image, ImageOps

    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
    try:
        # 进入受管理区域：调用 Image.open（调用 BytesIO（data） 得到的结果） 得到的结果；退出时由上下文管理器收尾。
        # 区域变量 source：原始来源。
        with Image.open(BytesIO(data), formats=("PNG", "JPEG", "GIF", "WEBP")) as source:
            # 分支条件：由 source.width * source.height 计算得到的值 大于 40000000。
            if source.width * source.height > 40_000_000:
                # 抛出 调用 ValueError（文本 'too many pixels · limit 40 MP'） 得到的结果，让上层按错误路径处理。
                raise ValueError("too many pixels · limit 40 MP")
            # jpeg：jpeg；此处设为 mime 等于 文本 'image/jpeg'。
            jpeg = mime == "image/jpeg"
            # source.thumbnail：执行thumbnail，传入 包含 2 项的元组, Image.Resampling.LANCZOS。
            source.thumbnail((4096, 4096), Image.Resampling.LANCZOS)
            # image：当前图片；此处设为 调用 ImageOps.exif_transpose(source).convert（按 jpeg 选择两个候选值之一） 得到的结果。
            image = ImageOps.exif_transpose(source).convert("RGB" if jpeg else "RGBA")
            # 遍历 生成整数遍历范围（8）；逐项处理以保留条目之间的对应关系。
            # 循环变量 _：内部辅助操作。
            for _ in range(8):
                # out：逐步构建的输出；此处设为 调用 BytesIO 得到的结果。
                out = BytesIO()
                # 分支条件：jpeg。
                if jpeg:
                    # image.save：保存当前状态。
                    image.save(out, "JPEG", quality=90)
                else:
                    # image.save：保存当前状态。
                    image.save(out, "PNG")
                # 分支条件：调用 out.tell 得到的结果 不大于 limit。
                if out.tell() <= limit:
                    # 将 调用 out.getvalue 得到的结果 返回给调用方；本函数到此结束。
                    return out.getvalue()
                # Preserve small text: scale by the estimated excess area, not a fixed half each time.
                # scale：scale；此处设为 调用 min（0.9, 由 (limit / out.tell()) ** 0.5 * 0.96 计算得到的值） 得到的结果。
                scale = min(0.9, (limit / out.tell()) ** 0.5 * 0.96)
                # size：当前大小；此处设为 构造不可变序列（遍历并筛选后生成 max(1, round(n * scale))）。
                # 推导式变量 n：从 image.size 逐项取得；仅在本推导式中使用。
                size = tuple(max(1, round(n * scale)) for n in image.size)
                # 更新 image，采用 调用 image.resize（size, Image.Resampling.LANCZOS） 得到的结果。
                image = image.resize(size, Image.Resampling.LANCZOS)
    # 捕获 (OSError, SyntaxError, Image.DecompressionBombError)，在此执行对应的处理策略。
    # 异常变量 exc：保留本次失败原因，供此处理分支使用。
    except (OSError, SyntaxError, Image.DecompressionBombError) as exc:
        # 抛出 调用 ValueError（文本 'could not read this image'） 得到的结果，让上层按错误路径处理。
        raise ValueError("could not read this image") from exc
    # 抛出 调用 ValueError（文本 'too large after resizing'） 得到的结果，让上层按错误路径处理。
    raise ValueError("too large after resizing")
