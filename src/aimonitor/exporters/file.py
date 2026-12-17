from aimonitor.exporters.base import BaseExporter, HTTPBaseExporter
from aimonitor.core.event import BaseSignal, SignalType
from aimonitor.utils.logger import logger
from aimonitor.exporters.base import with_retry


import httpx
import asyncio
from datetime import datetime
from datetime import timezone
from collections.abc import Sequence
from typing import List, Literal, Optional
from aiofiles import os
from typing import Protocol
import aiofiles
from pathlib import Path


class AsyncWritable(Protocol):
    async def write(self, data: str) -> int: ...
    async def writelines(self, lines: List[str]) -> None: ...
    async def close(self) -> None: ...
    async def flush(self) -> None: ...
    @property
    def closed(self) -> bool: ...

class FileExporter(BaseExporter):

    SUPPORTED_SIGNALS = {
        SignalType.MCPTOOL,
        SignalType.TOOL_CALL,
        SignalType.LLM_CALL,
        SignalType.LLM_STREAMING_CALL,
        SignalType.LOG,
        SignalType.METRIC,
        SignalType.SPAN,
    }

    def __init__(
            self, base_uri: str | Path = Path("./logs"),
            mode: Literal['a', 'w', 'x'] = 'a',
            max_bytes: float = (1024 * 10.0 * 1024)
        ):
        super().__init__()
        self.base_uri = Path(base_uri)
        self.mode = mode
        self.client: Optional[AsyncWritable] = None
        self.max_bytes = max_bytes
        #self.current_size = 0

        # make sure it exists
        self.base_uri.mkdir(parents=True, exist_ok=True) 

        # rotation vars
        self.rotation = 1
        self.date: datetime = datetime.now(timezone.utc).date()
        self.file_uri: str = self._generate_uri()

    def _is_date_today(self) -> bool:
        return self.date == datetime.now(timezone.utc).date()

    def _generate_uri(self):
        return self.base_uri / f"{self.date.strftime(r'%Y-%m-%d')}_logfile{'_' + str(self.rotation) if self.rotation > 1 else ''}.jsonl"

    async def _check_and_rotate(self, incoming_file_size):
        # Check if we are need to update date
        if not self._is_date_today():
            await self.close()
            self.date = datetime.now(timezone.utc).date() # Update date
            self.rotation = 1 # Reset rotation to 1
            file_uri = Path(self._generate_uri()) # Regenerate file uri
            self.file_uri = file_uri
            await self.connect()
        
        if self.file_uri.stat().st_size + incoming_file_size >= self.max_bytes:
            await self.close()
            self.rotation += 1
            self.file_uri = self._generate_uri()
            await self.connect()

    async def connect(self) -> None:
        self.client = await aiofiles.open(self.file_uri, mode=self.mode)
        #self.current_size = self.file_uri.stat().st_size if self.file_uri.exists() else 0

    async def close(self) -> None:
        if self.client and not self.client.closed:
            await self.client.close()  
        
    @with_retry
    async def export(self, event_batch: Sequence[BaseSignal]) -> None:
        if not self.client:
            logger.error(f"client for {self.__class__.__name__} not initialized")
        lines = []
        for event in event_batch:
            if event.event_type not in self.SUPPORTED_SIGNALS:
                logger.warning(
                    "Event type '%s' with id: '%s' is not supported by FileExporter. Skipping export for event.",
                    event.event_type,
                    event.id
                )
            else:
                lines.append(f"{datetime.now(timezone.utc)}: {event.model_dump_json()}\n")

        bytes_lines = len(bytes("".join(lines).encode()))

        await self._check_and_rotate(incoming_file_size=bytes_lines)

        await self.client.writelines(lines)
        await self.client.flush()

    async def healthcheck(self) -> bool:
        """
        Health check for the FileExporter. This exporter is considered healthy if it can write to the file.
        """
        success = True
        try:
            test_file_uri = self.base_uri / "healthcheck_test_file.txt"
            async with aiofiles.open(test_file_uri, mode='w') as test_file:
                await test_file.write("Health check test.")
            await os.remove(test_file_uri)
        except Exception as e:
            logger.error(f"Health check failed for FileExporter: {e}")
            success = False

        if success:
            logger.info("Health check passed for FileExporter.")
        else:
            logger.error("Health check failed for FileExporter.")

        return success
    
    async def describe(self) -> dict[str, object]:
        """
        Return diagnostic details for the FileExporter, including the current file and its size.
        """
        if not self.client:
            return {"status": "unhealthy", "message": "FileExporter is not connected."}

        file_size = self.file_uri.stat().st_size if self.file_uri.exists() else 0
        return {
            "status": "healthy",
            "message": "FileExporter is operational.",
            "current_file": str(self.file_uri),
            "file_size_bytes": file_size,
            "rotation": self.rotation,
            "date": str(self.date),
        }
    
    async def recover(self) -> bool:
        """
        Attempt to recover the FileExporter. Recovery is considered successful if the file can be opened for writing.
        """
        try:
            if not self.client:
                self.client = await aiofiles.open(self.file_uri, mode='a')
            return True
        except Exception as e:
            logger.error(f"Recovery failed for FileExporter: {e}")
            return False