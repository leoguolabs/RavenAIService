"""
数据验证工具模块
"""

import hashlib
import os
import re
from pathlib import Path
from typing import List, Tuple

from fastapi import UploadFile
from starlette.concurrency import run_in_threadpool

from app.config import settings
from app.exceptions import (
    UnsupportedFileTypeError,
    FileSizeExceededError,
    ValidationError
)
from app.tools.archive_tool import (
    ARCHIVE_MAGIC,
    SUPPORTED_ARCHIVE_EXTS,
    SUPPORTED_PACKET_CAPTURE_EXTS,
    SUPPORTED_SPREADSHEET_EXTS,
    SUPPORTED_TEXT_EXTS,
    check_archive_magic,
    is_text_stream,
)


BINARY_LOG_EXTENSIONS = tuple(sorted(
    SUPPORTED_ARCHIVE_EXTS | SUPPORTED_SPREADSHEET_EXTS | set(SUPPORTED_PACKET_CAPTURE_EXTS) | {".gz", ".bz2"}
))

# 文件名安全字符正则。\w 在 Python 3 中按 Unicode 匹配字母和数字，
# 因此可以安全接受中文等本地化文件名；空白只允许普通半角空格，
# 避免 \s 把换行、制表符等控制字符放进文件名。
SAFE_FILENAME_PATTERN = re.compile(r'^[\w.\- ()\[\]{}]+$')

# 最大文件名长度
MAX_FILENAME_LENGTH = 255


class FileValidator:
    """文件验证器"""
    
    def __init__(self):
        self.max_file_size = settings.max_file_size

    async def validate_upload_file(self, file: UploadFile) -> Tuple[bool, str]:
        """
        验证上传的文件
        
        Args:
            file: FastAPI UploadFile对象
            
        Returns:
            Tuple[bool, str]: (是否有效, 错误信息)
        """
        try:
            await self.validate_upload_file_or_raise(file)
            
            return True, ""
            
        except Exception as e:
            return False, str(e)

    async def validate_upload_file_or_raise(self, file: UploadFile) -> None:
        """Keep typed validation errors for callers that return actionable feedback."""
        self._validate_filename(file.filename)
        await self._validate_file_size(file)
        try:
            await self._validate_file_type(file)
        finally:
            await file.seek(0)

    def _validate_filename(self, filename: str):
        """验证文件名"""
        if not filename:
            raise ValidationError("文件名不能为空")
        
        if len(filename) > MAX_FILENAME_LENGTH:
            raise ValidationError(f"文件名长度不能超过{MAX_FILENAME_LENGTH}个字符")
        
        # 检查危险字符
        if not SAFE_FILENAME_PATTERN.match(filename):
            raise ValidationError("文件名包含不安全的字符")
        
        # 检查是否为隐藏文件或系统文件
        if filename.startswith('.') or filename.startswith('~'):
            raise ValidationError("不支持隐藏文件或临时文件")
        
        # 检查路径遍历攻击
        if '..' in filename or '/' in filename or '\\' in filename:
            raise ValidationError("文件名不能包含路径分隔符")

    async def _validate_file_type(self, file: UploadFile) -> None:
        filename = file.filename.lower()
        if filename.endswith(BINARY_LOG_EXTENSIONS):
            return

        extension = Path(filename).suffix
        if extension in SUPPORTED_TEXT_EXTS:
            # 历史日志包有时使用 .log 等文本后缀，工作区会按压缩格式解包。
            header = await file.read(512)
            if any(check_archive_magic(header, ext) for ext in ARCHIVE_MAGIC):
                return
            await file.seek(0)
        if await run_in_threadpool(is_text_stream, file.file):
            return

        raise UnsupportedFileTypeError(extension or "unknown", ["任意后缀的纯文本", *BINARY_LOG_EXTENSIONS])

    async def _validate_file_size(self, file: UploadFile):
        """优先使用 multipart 解析器累计的文件大小。"""
        await file.seek(0)
        file_size = file.size
        if file_size is None:
            file_size = await run_in_threadpool(file.file.seek, 0, os.SEEK_END)
            await file.seek(0)

        if file_size > self.max_file_size:
            raise FileSizeExceededError(file_size, self.max_file_size)

    def sanitize_filename(self, filename: str) -> str:
        """清理文件名"""
        if not filename:
            return "unnamed_file"
        
        # 移除路径
        filename = filename.split('/')[-1].split('\\')[-1]
        
        # 限制长度
        if len(filename) > MAX_FILENAME_LENGTH:
            name, ext = filename.rsplit('.', 1) if '.' in filename else (filename, '')
            max_name_length = MAX_FILENAME_LENGTH - len(ext) - 1 if ext else MAX_FILENAME_LENGTH
            filename = name[:max_name_length]
            if ext:
                filename += '.' + ext
        
        # 替换不安全字符
        filename = re.sub(r'[^\w.\-\s()[\]{}]', '_', filename)
        
        # 移除多余的空格和下划线
        filename = re.sub(r'[_\s]+', '_', filename).strip('_')
        
        return filename

    async def calculate_file_checksum(self, file: UploadFile, algorithm: str = 'sha256') -> str:
        """计算文件校验和"""
        # 重置文件指针
        await file.seek(0)
        
        # 选择哈希算法
        if algorithm.lower() == 'md5':
            hasher = hashlib.md5()
        elif algorithm.lower() == 'sha1':
            hasher = hashlib.sha1()
        elif algorithm.lower() == 'sha256':
            hasher = hashlib.sha256()
        else:
            raise ValidationError(f"不支持的哈希算法: {algorithm}")
        
        # 分块读取文件计算哈希
        chunk_size = 8192
        while True:
            chunk = await file.read(chunk_size)
            if not chunk:
                break
            hasher.update(chunk)
        
        # 重置文件指针
        await file.seek(0)
        
        return hasher.hexdigest()


class RequestValidator:
    """请求验证器"""
    
    @staticmethod
    def validate_log_id(log_id: str) -> bool:
        """验证日志ID格式"""
        if not log_id:
            raise ValidationError("日志ID不能为空")
        
        # UUID格式验证
        uuid_pattern = re.compile(
            r'^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$',
            re.IGNORECASE
        )
        
        if not uuid_pattern.match(log_id):
            raise ValidationError("无效的日志ID格式")
        
        return True

    @staticmethod
    def validate_log_ids(log_ids: List[str]) -> bool:
        """验证日志ID列表"""
        if not log_ids:
            raise ValidationError("日志ID列表不能为空")
        
        if len(log_ids) > 100:
            raise ValidationError("单次操作的日志数量不能超过100个")
        
        # 检查重复ID
        if len(set(log_ids)) != len(log_ids):
            raise ValidationError("日志ID列表中不能有重复项")
        
        # 验证每个ID
        for log_id in log_ids:
            RequestValidator.validate_log_id(log_id)
        
        return True

    @staticmethod
    def validate_search_keyword(keyword: str) -> bool:
        """验证搜索关键词"""
        if not keyword:
            return True
        
        if len(keyword) < 2:
            raise ValidationError("搜索关键词至少需要2个字符")
        
        if len(keyword) > 100:
            raise ValidationError("搜索关键词不能超过100个字符")
        
        # 检查SQL注入等危险字符
        dangerous_patterns = [
            r"['\"`;]",  # SQL注入
            r"<script",  # XSS
            r"javascript:",  # JavaScript执行
        ]
        
        for pattern in dangerous_patterns:
            if re.search(pattern, keyword, re.IGNORECASE):
                raise ValidationError("搜索关键词包含不安全的字符")
        
        return True


# 创建全局验证器实例
file_validator = FileValidator()
request_validator = RequestValidator()
