from __future__ import annotations

import html
import json
import os
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import yaml


ROOT_DIR = Path(__file__).resolve().parents[1]
YAML_PATH = ROOT_DIR / "input" / "SEESII_general.yaml"
IMAGE_MAPPING_PATH = ROOT_DIR / "input" / "image_mapping.json"
OUTPUT_PATH = ROOT_DIR / "output" / "SEESII_general.html"

GLOBAL_LAYOUT_KEYS = {"全局排版", "全局版式"}
PAGE_GROUP_KEYS = ["封面", "目录", "普通章节", "固定章节", "废弃处理", "封底"]
SKIP_NEW_STRUCTURE_KEYS = {"元信息", "全局排版", "全局版式", "全局设置", "metadata", "meta"}
CONFIRM_PARAM_MARK = "<待和开发、设计确认参数>"
ESCAPED_CONFIRM_PARAM_MARK = html.escape(CONFIRM_PARAM_MARK, quote=True)


def load_yaml() -> Any:
    """读取 input/SEESII_general.yaml。"""
    with YAML_PATH.open("r", encoding="utf-8") as f:
        return yaml.safe_load(f)


def load_image_mapping() -> dict[str, list[str]]:
    """读取 input/image_mapping.json；缺失或格式错误时返回空 dict。"""
    if not IMAGE_MAPPING_PATH.exists():
        return {}

    try:
        with IMAGE_MAPPING_PATH.open("r", encoding="utf-8") as f:
            data = json.load(f)
    except json.JSONDecodeError as exc:
        print(f"image_mapping.json 格式错误：{exc}")
        return {}

    if not isinstance(data, dict):
        print("image_mapping.json 格式错误：顶层必须是对象")
        return {}

    mapping: dict[str, list[str]] = {}
    for key, value in data.items():
        if isinstance(value, list):
            mapping[str(key)] = [str(item) for item in value if item]
        elif value:
            mapping[str(key)] = [str(value)]
        else:
            mapping[str(key)] = []
    return mapping


def normalize_kv_list(value: Any) -> Any:
    """把 [{'字段': '值'}] 这类 YAML 列表合并成 dict。"""
    if isinstance(value, dict):
        return value

    if isinstance(value, list) and all(isinstance(item, dict) for item in value):
        merged: dict[str, Any] = {}
        for item in value:
            merged.update(item)
        return merged

    return value


def is_empty(value: Any) -> bool:
    return value is None or value == "" or value == [] or value == {}


def get_first(data: Any, *keys: str, default: Any = None) -> Any:
    if not isinstance(data, dict):
        return default
    for key in keys:
        if key in data and not is_empty(data[key]):
            return data[key]
    return default


def is_page_like(value: Any) -> bool:
    if not isinstance(value, dict):
        return False
    page_keys = {"页面名称", "页面类型", "页面顺序", "页面说明", "包含模块", "模块", "页面图片"}
    return any(key in value for key in page_keys)


def make_page(raw_page: Any, group_name: str, page_index: int, fallback_name: str | None = None) -> dict[str, Any]:
    if not isinstance(raw_page, dict):
        raw_page = {"页面说明": raw_page}

    page_name = get_first(raw_page, "页面名称", default=fallback_name or group_name or f"页面 {page_index}")
    page_type = get_first(raw_page, "页面类型", default="")
    has_page_order = "页面顺序" in raw_page and not is_empty(raw_page["页面顺序"])
    page_order = get_first(raw_page, "页面顺序", default=page_index)
    page_description = get_first(raw_page, "页面说明", default="")

    return {
        "page_index": page_index,
        "source_index": page_index,
        "_has_page_order": has_page_order,
        "页面名称": page_name,
        "页面类型": page_type,
        "页面顺序": page_order,
        "页面说明": page_description,
        "所属分组": group_name or page_name,
        "原始页面数据": raw_page,
    }


def merge_global_layout_part(global_parts: dict[str, Any], key: str, value: Any) -> None:
    """保留全局排版/全局版式来源名称，便于顶部卡片分区展示。"""
    if key in global_parts:
        existing = global_parts[key]
        if isinstance(existing, list):
            existing.append(value)
        else:
            global_parts[key] = [existing, value]
    else:
        global_parts[key] = value


def extract_global_layout(data: Any) -> dict[str, Any]:
    global_parts: dict[str, Any] = {}

    def scan_mapping(mapping: dict[str, Any]) -> None:
        for key, value in mapping.items():
            if key in GLOBAL_LAYOUT_KEYS:
                merge_global_layout_part(global_parts, key, value)

    if isinstance(data, dict):
        scan_mapping(data)

        if "SEESII说明书页面结构" in data and isinstance(data["SEESII说明书页面结构"], list):
            for item in data["SEESII说明书页面结构"]:
                if isinstance(item, dict):
                    scan_mapping(item)

        if "说明书" in data and isinstance(data["说明书"], dict):
            scan_mapping(data["说明书"])

    return global_parts


def split_global_and_pages(data: Any) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """拆出全局排版数据和真正页面；全局排版不进入页面列表。"""
    return extract_global_layout(data), collect_pages(data)


def collect_pages_from_group(value: Any, group_name: str) -> list[tuple[Any, str | None]]:
    """把新结构中的一个分组转换为待编号页面。"""
    pages: list[tuple[Any, str | None]] = []

    if isinstance(value, list):
        for item in value:
            if isinstance(item, dict) and len(item) == 1 and not is_page_like(item):
                only_key = next(iter(item))
                only_value = item[only_key]
                pages.extend(collect_pages_from_group(only_value, str(only_key)))
            else:
                pages.append((item, None))
        return pages

    if isinstance(value, dict):
        if is_page_like(value):
            pages.append((value, group_name))
            return pages

        for key, child in value.items():
            if key in SKIP_NEW_STRUCTURE_KEYS:
                continue
            if isinstance(child, (dict, list)):
                child_pages = collect_pages_from_group(child, group_name)
                if child_pages:
                    for page_data, fallback in child_pages:
                        pages.append((page_data, fallback or str(key)))
                else:
                    pages.append((child, str(key)))
            else:
                pages.append(({"页面名称": str(key), "页面说明": child}, str(key)))
        return pages

    if not is_empty(value):
        pages.append(({"页面名称": group_name, "页面说明": value}, group_name))

    return pages


def collect_pages(data: Any) -> list[dict[str, Any]]:
    """从旧结构或新结构中提取统一页面列表。"""
    pages: list[dict[str, Any]] = []

    def add_page(raw_page: Any, group_name: str = "", fallback_name: str | None = None) -> None:
        pages.append(make_page(raw_page, group_name, len(pages) + 1, fallback_name))

    def sort_and_reindex() -> list[dict[str, Any]]:
        sorted_pages = sorted(pages, key=page_sort_key)
        for index, page in enumerate(sorted_pages, start=1):
            page["page_index"] = index
        return sorted_pages

    root = data
    if isinstance(data, dict) and "SEESII说明书页面结构" in data:
        root = data["SEESII说明书页面结构"]

    if isinstance(root, list):
        for item in root:
            if not isinstance(item, dict):
                continue
            if any(key in GLOBAL_LAYOUT_KEYS for key in item) and len(item) == 1:
                continue
            if is_page_like(item):
                group_name = str(get_first(item, "页面名称", default=""))
                add_page(item, group_name)
            elif len(item) == 1:
                key = next(iter(item))
                if key in GLOBAL_LAYOUT_KEYS:
                    continue
                for page_data, fallback_name in collect_pages_from_group(item[key], str(key)):
                    add_page(page_data, str(key), fallback_name)
        return sort_and_reindex()

    if isinstance(data, dict) and "说明书" in data and isinstance(data["说明书"], dict):
        root = data["说明书"]

    if isinstance(root, dict):
        for group_key in PAGE_GROUP_KEYS:
            if group_key not in root:
                continue
            for page_data, fallback_name in collect_pages_from_group(root[group_key], group_key):
                add_page(page_data, group_key, fallback_name)

        for key, value in root.items():
            if key in SKIP_NEW_STRUCTURE_KEYS or key in PAGE_GROUP_KEYS:
                continue
            if is_page_like(value):
                add_page(value, str(key), str(key))
            elif isinstance(value, (dict, list)):
                for page_data, fallback_name in collect_pages_from_group(value, str(key)):
                    add_page(page_data, str(key), fallback_name)

    if not pages and is_page_like(data):
        add_page(data, "", None)

    return sort_and_reindex()


def numeric_page_order(value: Any) -> float | None:
    try:
        return float(str(value).strip())
    except (TypeError, ValueError):
        return None


def page_sort_key(page: dict[str, Any]) -> tuple[int, float | int, int]:
    source_index = int(page.get("source_index") or page.get("page_index") or 0)
    if page.get("_has_page_order"):
        numeric_order = numeric_page_order(page.get("页面顺序"))
        if numeric_order is not None:
            return (0, numeric_order, source_index)
    return (1, source_index, source_index)


def normalize_image_list(value: Any) -> list[str]:
    if is_empty(value):
        return []
    if isinstance(value, str):
        return [value]
    if isinstance(value, list):
        images: list[str] = []
        for item in value:
            images.extend(normalize_image_list(item))
        return images
    if isinstance(value, dict):
        images: list[str] = []
        for item in value.values():
            images.extend(normalize_image_list(item))
        return images
    return [str(value)]


def is_http_url(path_text: str) -> bool:
    return path_text.startswith(("http://", "https://"))


def to_html_image_path(image_path: str) -> str:
    path_text = image_path.strip().replace("\\", "/")
    if not path_text:
        return ""

    if is_http_url(path_text):
        return path_text

    if path_text.startswith("../"):
        return path_text

    path_obj = Path(path_text)
    if not path_obj.is_absolute():
        path_obj = ROOT_DIR / path_text

    try:
        relative = os.path.relpath(path_obj, OUTPUT_PATH.parent)
    except ValueError:
        relative = path_text

    return relative.replace("\\", "/")


def image_path_for_html(image_path: str) -> str:
    return to_html_image_path(image_path)


def get_images_for_page(page: dict[str, Any], image_mapping: dict[str, list[str]]) -> list[str]:
    raw_page = page.get("原始页面数据", {})
    images = normalize_image_list(get_first(raw_page, "页面图片", default=[]))

    page_name = str(page.get("页面名称", ""))
    group_name = str(page.get("所属分组", ""))
    page_order = str(page.get("页面顺序", "")).strip()

    if not images and page_name in image_mapping:
        images = normalize_image_list(image_mapping[page_name])

    if not images and group_name in image_mapping:
        images = normalize_image_list(image_mapping[group_name])

    if not images and page_order:
        fallback_keys = [page_order, f"Page {page_order}", f"page{page_order}"]
        for key in fallback_keys:
            if key in image_mapping:
                images = normalize_image_list(image_mapping[key])
                break

    html_paths: list[str] = []
    seen: set[str] = set()
    for image in images:
        html_path = to_html_image_path(image)
        if html_path and html_path not in seen:
            seen.add(html_path)
            html_paths.append(html_path)
    return html_paths


def esc(value: Any) -> str:
    if value is None:
        return ""
    return html.escape(str(value), quote=True)


def render_text(value: Any) -> str:
    escaped = esc(value)
    return escaped.replace(
        ESCAPED_CONFIRM_PARAM_MARK,
        f'<span class="confirm-param">{ESCAPED_CONFIRM_PARAM_MARK}</span>',
    )


def render_value(value: Any) -> str:
    value = normalize_kv_list(value)
    if is_empty(value):
        return "无"
    if isinstance(value, dict):
        parts = []
        for key, item in value.items():
            parts.append(f"<div><strong>{render_text(key)}：</strong>{render_value(item)}</div>")
        return "".join(parts)
    if isinstance(value, list):
        return "".join(f"<div>{render_value(item)}</div>" for item in value) or "无"
    return render_text(value)


def render_nested_data(data: Any, level: int = 0) -> str:
    """用层级信息块渲染任意 YAML 数据，避免把结构 dump 成纯文本。"""
    data = normalize_kv_list(data)

    if is_empty(data):
        return '<div class="empty-note">无</div>'

    if isinstance(data, dict):
        parts = []
        for key, value in data.items():
            if isinstance(normalize_kv_list(value), (dict, list)):
                parts.append(
                    '<div class="nested-card">'
                    f'<div class="nested-title">{render_text(key)}</div>'
                    f'{render_nested_data(value, level + 1)}'
                    '</div>'
                )
            else:
                parts.append(
                    '<div class="info-row">'
                    f'<div class="info-label">{render_text(key)}</div>'
                    f'<div class="info-value">{render_value(value)}</div>'
                    '</div>'
                )
        return '<div class="nested-list">' + "".join(parts) + "</div>"

    if isinstance(data, list):
        parts = []
        for index, item in enumerate(data, start=1):
            normalized_item = normalize_kv_list(item)
            if isinstance(normalized_item, (dict, list)):
                parts.append(
                    '<div class="nested-card">'
                    f'<div class="nested-title">项目 {index}</div>'
                    f'{render_nested_data(normalized_item, level + 1)}'
                    '</div>'
                )
            else:
                parts.append(
                    '<div class="info-row">'
                    f'<div class="info-label">项目 {index}</div>'
                    f'<div class="info-value">{render_value(normalized_item)}</div>'
                    '</div>'
                )
        return '<div class="nested-list">' + "".join(parts) + "</div>"

    return (
        '<div class="info-row">'
        '<div class="info-label">内容</div>'
        f'<div class="info-value">{render_value(data)}</div>'
        '</div>'
    )


def render_layout_table(layout_data: Any) -> str:
    layout_data = normalize_kv_list(layout_data)

    if is_empty(layout_data):
        rows = [("无", "无")]
    elif isinstance(layout_data, dict):
        rows = [(key, value) for key, value in layout_data.items()]
    elif isinstance(layout_data, list):
        rows = []
        for index, item in enumerate(layout_data, start=1):
            if isinstance(item, dict):
                normalized = normalize_kv_list([item])
                if isinstance(normalized, dict):
                    rows.extend((key, value) for key, value in normalized.items())
                else:
                    rows.append((f"项目 {index}", item))
            else:
                rows.append((f"项目 {index}", item))
        if not rows:
            rows = [("无", "无")]
    else:
        rows = [("内容", layout_data)]

    body = "".join(
        "<tr>"
        f"<th>{render_text(field)}</th>"
        f"<td>{render_value(content)}</td>"
        "</tr>"
        for field, content in rows
    )
    return f'<table class="layout-table"><thead><tr><th>字段</th><th>内容</th></tr></thead><tbody>{body}</tbody></table>'


def render_global_layout_card(global_layout_data: dict[str, Any]) -> str:
    if not global_layout_data:
        return ""

    meta_rows = (
        '<div class="global-meta">'
        f'<span>YAML: {esc(YAML_PATH.name)}</span>'
        '<span>图片目录: images/</span>'
        f'<span>配置块: {len(global_layout_data)}</span>'
        '</div>'
    )

    return (
        '<section class="global-card">'
        '<div class="global-card-header">'
        '<div>'
        '<div class="page-index">Global Layout</div>'
        '<h2>产品说明书布局规范</h2>'
        '</div>'
        f'{meta_rows}'
        '</div>'
        '<div class="global-card-body">'
        f'{render_nested_data(global_layout_data)}'
        '</div>'
        '</section>'
    )


def render_info_rows(data: dict[str, Any], fields: list[str]) -> str:
    rows = []
    for field in fields:
        value = get_first(data, field, default=None)
        if is_empty(value):
            continue
        rows.append(
            '<div class="info-row">'
            f'<div class="info-label">{render_text(field)}</div>'
            f'<div class="info-value">{render_value(value)}</div>'
            "</div>"
        )
    if not rows:
        return '<div class="empty-note">无</div>'
    return "".join(rows)


def render_page_layout_params(value: Any) -> str:
    if isinstance(value, dict):
        return render_nested_data(value)

    if isinstance(value, list):
        items = [item for item in value if not is_empty(item)]
    elif isinstance(value, str):
        items = [item.strip() for item in value.replace(";", "；").split("；") if item.strip()]
    else:
        items = [value] if not is_empty(value) else []

    if not items:
        return '<div class="empty-note">无</div>'

    return (
        '<ul class="page-layout-param-list">'
        + "".join(f"<li>{render_value(item)}</li>" for item in items)
        + "</ul>"
    )


def render_page_level_layout_card(layout_data: Any) -> str:
    layout_data = normalize_kv_list(layout_data)
    if is_empty(layout_data):
        return ""

    if not isinstance(layout_data, dict):
        sections = [("内容", layout_data)]
    else:
        sections = list(layout_data.items())

    section_html = []
    for key, value in sections:
        if key == "参数":
            content_html = render_page_layout_params(value)
        elif isinstance(value, (dict, list)):
            content_html = render_nested_data(value)
        else:
            content_html = render_value(value)

        section_html.append(
            '<div class="page-layout-section">'
            f'<div class="page-layout-section-title">{render_text(key)}</div>'
            f'<div class="page-layout-section-content">{content_html}</div>'
            '</div>'
        )

    return (
        '<div class="page-layout-card">'
        '<div class="page-layout-title">页面级layout</div>'
        f'{"".join(section_html)}'
        '</div>'
    )


def get_modules(raw_page: dict[str, Any]) -> list[dict[str, Any]]:
    modules = get_first(raw_page, "包含模块", "模块", default=[])
    if is_empty(modules):
        return []

    if isinstance(modules, dict):
        if get_first(modules, "模块名称", "模块类型", "模块说明", "包含元素", "元素", default=None):
            return [modules]
        result = []
        for key, value in modules.items():
            if isinstance(value, dict):
                value = dict(value)
                value.setdefault("模块名称", key)
                result.append(value)
            else:
                result.append({"模块名称": key, "模块说明": value})
        return result

    if isinstance(modules, list):
        result = []
        for item in modules:
            if isinstance(item, dict):
                if len(item) == 1 and not get_first(item, "模块名称", "模块类型", "模块说明", default=None):
                    key = next(iter(item))
                    value = item[key]
                    if isinstance(value, dict):
                        value = dict(value)
                        value.setdefault("模块名称", key)
                        result.append(value)
                    else:
                        result.append({"模块名称": key, "模块说明": value})
                else:
                    result.append(item)
            else:
                result.append({"模块名称": str(item)})
        return result

    return [{"模块名称": str(modules)}]


def get_elements(module: dict[str, Any]) -> list[dict[str, Any]]:
    elements = get_first(module, "包含元素", "元素", default=[])
    if is_empty(elements):
        return []

    if isinstance(elements, dict):
        if get_first(elements, "元素名称", "元素类型", "元素用途", "layout", "版式", default=None):
            return [elements]
        result = []
        for key, value in elements.items():
            if isinstance(value, dict):
                value = dict(value)
                value.setdefault("元素名称", key)
                result.append(value)
            else:
                result.append({"元素名称": key, "元素用途": value})
        return result

    if isinstance(elements, list):
        result = []
        for item in elements:
            if isinstance(item, dict):
                if len(item) == 1 and not get_first(item, "元素名称", "元素类型", "元素用途", default=None):
                    key = next(iter(item))
                    value = item[key]
                    if isinstance(value, dict):
                        value = dict(value)
                        value.setdefault("元素名称", key)
                        result.append(value)
                    else:
                        result.append({"元素名称": key, "元素用途": value})
                else:
                    result.append(item)
            else:
                result.append({"元素名称": str(item)})
        return result

    return [{"元素名称": str(elements)}]


def render_badge(text: Any) -> str:
    if is_empty(text):
        return ""
    return f'<span class="type-badge">{render_text(text)}</span>'


def render_modules(raw_page: dict[str, Any]) -> str:
    modules = get_modules(raw_page)
    if not modules:
        return '<div class="empty-note">无包含模块</div>'

    html_parts = []
    for module_index, module in enumerate(modules, start=1):
        module_name = get_first(module, "模块名称", default=f"模块 {module_index}")
        module_type = get_first(module, "模块类型", default="")
        module_layout = get_first(module, "layout", "版式", default=None)
        elements = get_elements(module)

        element_parts = []
        for element_index, element in enumerate(elements, start=1):
            element_name = get_first(element, "元素名称", default=f"元素 {element_index}")
            element_type = get_first(element, "元素类型", default="")
            element_layout = get_first(element, "layout", "版式", default=None)
            layout_html = render_layout_table(element_layout)

            element_parts.append(
                '<div class="element-card">'
                '<div class="element-title">'
                f'<span>{render_text(element_name)}</span>{render_badge(element_type)}'
                '</div>'
                f'{render_info_rows(element, ["元素名称", "元素类型", "元素用途"])}'
                '<div class="layout-block">'
                '<div class="subsection-title">layout</div>'
                f'{layout_html}'
                '</div>'
                '</div>'
            )

        if not element_parts:
            element_parts.append('<div class="empty-note">无包含元素</div>')

        module_layout_html = ""
        if not is_empty(module_layout):
            module_layout_html = (
                '<div class="layout-block">'
                '<div class="subsection-title">layout</div>'
                f'{render_layout_table(module_layout)}'
                '</div>'
            )

        html_parts.append(
            '<div class="module-card">'
            '<div class="module-title">'
            f'<span>{render_text(module_name)}</span>{render_badge(module_type)}'
            '</div>'
            f'{render_info_rows(module, ["模块名称", "模块类型", "模块说明"])}'
            f'{module_layout_html}'
            '<div class="elements-section">'
            '<div class="subsection-title">包含元素</div>'
            f'{"".join(element_parts)}'
            '</div>'
            '</div>'
        )

    return "".join(html_parts)


def image_count_text(count: int) -> str:
    return f"{count} 张图"


def image_filename(path_text: str) -> str:
    if is_http_url(path_text):
        parsed = urlparse(path_text)
        name = Path(parsed.path).name
        return name or path_text
    return Path(path_text.replace("\\", "/")).name


def render_page_card(page: dict[str, Any], images: list[str]) -> str:
    raw_page = page.get("原始页面数据", {})
    page_name = page.get("页面名称", "")
    page_layout = get_first(raw_page, "layout", "版式", default=None)
    page_level_layout = get_first(raw_page, "页面级layout", "页面级版式", default=None)
    page_info = dict(raw_page) if isinstance(raw_page, dict) else {}
    page_info.update(
        {
            "页面名称": page.get("页面名称"),
            "页面类型": page.get("页面类型"),
            "页面说明": page.get("页面说明"),
            "页面顺序": page.get("页面顺序"),
            "所属分组": page.get("所属分组"),
        }
    )

    if images:
        image_html = "".join(
            '<figure class="page-image-item">'
            f'<img src="{esc(src)}" alt="{esc(image_filename(src))}">'
            f'<figcaption>{render_text(image_filename(src))}</figcaption>'
            '</figure>'
            for src in images
        )
    else:
        image_html = '<div class="image-placeholder">暂无页面图片</div>'

    page_level_layout_html = render_page_level_layout_card(page_level_layout)

    page_layout_html = ""
    if not is_empty(page_layout):
        page_layout_html = (
            '<div class="layout-block">'
            '<div class="subsection-title">layout</div>'
            f'{render_layout_table(page_layout)}'
            '</div>'
        )

    return (
        '<section class="page-card">'
        '<div class="page-card-header">'
        '<div>'
        f'<div class="page-index">Page {esc(page.get("page_index"))}</div>'
        f'<h2>{render_text(page_name)}</h2>'
        '</div>'
        f'<div class="image-count">{image_count_text(len(images))}</div>'
        '</div>'
        '<div class="page-card-body">'
        '<div class="structure-pane">'
        '<div class="pane-title">页面结构</div>'
        '<div class="info-group">'
        f'{render_info_rows(page_info, ["页面名称", "页面类型", "页面说明", "页面顺序"])}'
        '</div>'
        f'{page_level_layout_html}'
        f'{page_layout_html}'
        '<div class="modules-section">'
        '<div class="subsection-title">包含模块</div>'
        f'{render_modules(raw_page if isinstance(raw_page, dict) else {})}'
        '</div>'
        '</div>'
        '<div class="image-pane">'
        '<div class="image-pane-header">'
        '<div class="pane-title">页面图片</div>'
        f'<div class="image-count-small">{image_count_text(len(images))}</div>'
        '</div>'
        '<div class="image-scroll-box">'
        f'{image_html}'
        '</div>'
        '</div>'
        '</div>'
        '</section>'
    )


def build_html() -> None:
    print(f"读取 YAML: {YAML_PATH.relative_to(ROOT_DIR)}")
    data = load_yaml()
    print(f"读取图片映射: {IMAGE_MAPPING_PATH.relative_to(ROOT_DIR)}")
    image_mapping = load_image_mapping()
    global_layout_data, pages = split_global_and_pages(data)
    print(f"识别全局排版: {'是' if global_layout_data else '否'}")
    print(f"识别页面数量: {len(pages)}")

    rendered_cards = [render_global_layout_card(global_layout_data)]
    for page in pages:
        images = get_images_for_page(page, image_mapping)
        image_list_text = ", ".join(images) if images else "无"
        print(
            f"页面[{page.get('page_index')}] {page.get('页面名称')} -> "
            f"{image_count_text(len(images))}: {image_list_text}"
        )
        rendered_cards.append(render_page_card(page, images))

    cards = "".join(rendered_cards)
    yaml_name = YAML_PATH.name

    document = f"""<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>SEESII说明书页面结构</title>
  <style>
    :root {{
      --bg: #f4f6f8;
      --card: #ffffff;
      --line: #d9e0e7;
      --line-soft: #e8edf2;
      --text: #1f2933;
      --muted: #697586;
      --title: #111827;
      --accent: #245d72;
      --tag-bg: #e8f2f4;
      --soft: #f8fafc;
      --element: #fbfcfd;
      --shadow: 0 10px 28px rgba(31, 41, 51, 0.08);
    }}

    * {{
      box-sizing: border-box;
    }}

    body {{
      margin: 0;
      color: var(--text);
      background: var(--bg);
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "Microsoft YaHei", "PingFang SC", Arial, sans-serif;
      line-height: 1.55;
    }}

    .app {{
      width: min(1480px, calc(100% - 40px));
      margin: 0 auto;
      padding: 28px 0 48px;
    }}

    .topbar {{
      display: flex;
      align-items: flex-end;
      justify-content: space-between;
      gap: 24px;
      margin-bottom: 22px;
    }}

    h1 {{
      margin: 0 0 6px;
      color: var(--title);
      font-size: 30px;
      font-weight: 800;
      letter-spacing: 0;
    }}

    .source-file {{
      color: var(--muted);
      font-size: 14px;
    }}

    .page-total {{
      flex: 0 0 auto;
      padding: 9px 14px;
      border: 1px solid var(--line);
      border-radius: 8px;
      background: #fff;
      color: var(--accent);
      font-weight: 700;
    }}

    .confirm-param {{
      color: #dc2626;
      font-weight: 700;
    }}

    .global-card,
    .page-card {{
      margin-bottom: 24px;
      border: 1px solid var(--line);
      border-radius: 12px;
      background: var(--card);
      box-shadow: var(--shadow);
    }}

    .global-card {{
      overflow: hidden;
    }}

    .page-card {{
      overflow: visible;
    }}

    .global-card-header,
    .page-card-header {{
      display: flex;
      justify-content: space-between;
      align-items: center;
      gap: 18px;
      padding: 18px 22px;
      border-bottom: 1px solid var(--line);
      background: #edf3f6;
    }}

    .global-card-header {{
      background: #eef5f1;
    }}

    .global-card-body {{
      padding: 22px;
    }}

    .global-meta {{
      display: flex;
      flex-wrap: wrap;
      justify-content: flex-end;
      gap: 8px;
      color: var(--muted);
      font-size: 13px;
      font-weight: 700;
    }}

    .global-meta span {{
      padding: 6px 9px;
      border: 1px solid var(--line);
      border-radius: 8px;
      background: #fff;
    }}

    .page-index {{
      color: var(--accent);
      font-size: 13px;
      font-weight: 800;
      text-transform: uppercase;
    }}

    h2 {{
      margin: 2px 0 0;
      color: var(--title);
      font-size: 22px;
      font-weight: 800;
      letter-spacing: 0;
      overflow-wrap: anywhere;
    }}

    .image-count,
    .image-count-small {{
      color: var(--muted);
      font-weight: 700;
      white-space: nowrap;
    }}

    .page-card-body {{
      display: grid;
      grid-template-columns: minmax(0, 42%) minmax(0, 58%);
      align-items: start;
      min-width: 0;
    }}

    .structure-pane,
    .image-pane {{
      min-width: 0;
      padding: 22px;
    }}

    .structure-pane {{
      border-right: 1px solid var(--line);
      background: #fff;
    }}

    .image-pane {{
      position: sticky;
      top: 16px;
      align-self: start;
      background: #fbfcfd;
    }}

    .pane-title {{
      margin-bottom: 12px;
      color: var(--title);
      font-size: 17px;
      font-weight: 800;
    }}

    .image-pane-header {{
      margin-bottom: 12px;
    }}

    .image-count-small {{
      display: block;
      margin-top: 2px;
      font-size: 13px;
    }}

    .info-group,
    .module-card,
    .element-card,
    .nested-card,
    .nested-list {{
      min-width: 0;
    }}

    .info-row {{
      display: grid;
      grid-template-columns: 112px minmax(0, 1fr);
      gap: 12px;
      margin-bottom: 8px;
      padding: 10px 12px;
      border: 1px solid var(--line-soft);
      border-radius: 8px;
      background: var(--soft);
    }}

    .info-label {{
      color: var(--muted);
      font-size: 13px;
      font-weight: 700;
    }}

    .info-value {{
      min-width: 0;
      overflow-wrap: anywhere;
    }}

    .page-layout-card {{
      margin: 14px 0 0;
      padding: 14px 16px;
      border: 1px solid #d8e0ea;
      border-radius: 10px;
      background: #f8fafc;
    }}

    .page-layout-title {{
      margin-bottom: 10px;
      color: #0f172a;
      font-weight: 700;
    }}

    .page-layout-section {{
      margin-top: 10px;
      padding: 10px 12px;
      border-left: 4px solid #93c5fd;
      border-radius: 8px;
      background: #ffffff;
    }}

    .page-layout-section-title {{
      margin-bottom: 6px;
      color: #1e3a8a;
      font-weight: 700;
    }}

    .page-layout-section-content {{
      color: #0f172a;
      line-height: 1.75;
      white-space: normal;
      word-break: break-word;
    }}

    .page-layout-param-list {{
      margin: 0;
      padding-left: 22px;
    }}

    .page-layout-param-list li {{
      margin: 5px 0;
      line-height: 1.7;
    }}

    .subsection-title {{
      margin: 18px 0 10px;
      color: var(--title);
      font-size: 15px;
      font-weight: 800;
    }}

    .module-card {{
      margin-top: 14px;
      padding: 15px;
      border: 1px solid var(--line);
      border-radius: 10px;
      background: #fff;
    }}

    .nested-card {{
      margin-top: 10px;
      padding: 14px;
      border: 1px solid var(--line-soft);
      border-radius: 8px;
      background: #fff;
    }}

    .nested-title {{
      margin-bottom: 10px;
      color: var(--title);
      font-size: 15px;
      font-weight: 800;
      overflow-wrap: anywhere;
    }}

    .module-title,
    .element-title {{
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 10px;
      margin-bottom: 10px;
      color: var(--title);
      font-weight: 800;
      overflow-wrap: anywhere;
    }}

    .module-title {{
      font-size: 16px;
    }}

    .element-card {{
      margin-top: 10px;
      padding: 13px;
      border: 1px solid var(--line-soft);
      border-radius: 8px;
      background: var(--element);
    }}

    .element-title {{
      font-size: 15px;
    }}

    .type-badge {{
      flex: 0 1 auto;
      max-width: 42%;
      padding: 3px 8px;
      border-radius: 999px;
      background: var(--tag-bg);
      color: var(--accent);
      font-size: 12px;
      font-weight: 800;
      overflow-wrap: anywhere;
      text-align: center;
    }}

    .layout-block {{
      min-width: 0;
    }}

    .layout-table {{
      width: 100%;
      border-collapse: collapse;
      table-layout: fixed;
      overflow-wrap: anywhere;
      background: #fff;
    }}

    .layout-table th,
    .layout-table td {{
      padding: 9px 10px;
      border: 1px solid var(--line-soft);
      vertical-align: top;
      text-align: left;
    }}

    .layout-table thead th {{
      background: #eef3f5;
      color: var(--muted);
      font-size: 13px;
      font-weight: 800;
    }}

    .layout-table tbody th {{
      width: 32%;
      background: #f7f9fb;
      color: var(--muted);
      font-weight: 700;
    }}

    .page-image-item {{
      margin: 0 0 18px;
      padding: 10px;
      border: 1px solid var(--line);
      border-radius: 10px;
      background: #fff;
    }}

    .page-image-item:last-child {{
      margin-bottom: 0;
    }}

    .image-scroll-box {{
      max-height: calc(100vh - 180px);
      min-height: 520px;
      overflow-y: auto;
      padding: 16px;
      border: 1px solid var(--line);
      border-radius: 12px;
      background: #f8fafc;
    }}

    .page-image-item img {{
      display: block;
      width: 100%;
      max-width: 100%;
      height: auto;
      object-fit: contain;
      border: 1px solid var(--line-soft);
      border-radius: 8px;
      background: #fff;
    }}

    .page-image-item figcaption {{
      margin-top: 8px;
      color: var(--muted);
      font-size: 13px;
      text-align: center;
      overflow-wrap: anywhere;
    }}

    @media (max-height: 760px) {{
      .image-scroll-box {{
        min-height: 420px;
      }}
    }}

    .image-placeholder,
    .empty-note {{
      padding: 18px;
      border: 1px dashed #c4ccd5;
      border-radius: 10px;
      background: #f1f4f7;
      color: var(--muted);
      text-align: center;
      font-weight: 700;
    }}

    @media (max-width: 920px) {{
      .app {{
        width: min(100% - 24px, 1480px);
        padding-top: 18px;
      }}

      .topbar,
      .global-card-header,
      .page-card-header {{
        align-items: flex-start;
        flex-direction: column;
      }}

      .global-meta {{
        justify-content: flex-start;
      }}

      .page-card-body {{
        grid-template-columns: 1fr;
      }}

      .image-pane {{
        position: static;
      }}

      .image-scroll-box {{
        max-height: none;
        min-height: 0;
      }}

      .structure-pane {{
        border-right: 0;
        border-bottom: 1px solid var(--line);
      }}

      .info-row {{
        grid-template-columns: 96px minmax(0, 1fr);
      }}
    }}
  </style>
</head>
<body>
  <main class="app">
    <header class="topbar">
      <div>
        <h1>SEESII说明书页面结构</h1>
        <div class="source-file">YAML 文件：{esc(yaml_name)}</div>
      </div>
      <div class="page-total">共 {len(pages)} 个页面</div>
    </header>
    {cards}
  </main>
</body>
</html>
"""

    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT_PATH.write_text(document, encoding="utf-8")
    print(f"输出 HTML: {OUTPUT_PATH.relative_to(ROOT_DIR)}")


if __name__ == "__main__":
    build_html()
