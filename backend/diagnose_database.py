import os
import asyncio
import socket
from dotenv import load_dotenv
from urllib.parse import urlparse

load_dotenv()

url = os.getenv("DATABASE_URL")
parsed = urlparse(url)

print("Scheme:", parsed.scheme)
print("Hostname:", repr(parsed.hostname))
print("Port:", parsed.port)
print("Username:", parsed.username)
print("Database:", parsed.path)

async def test_dns():
    loop = asyncio.get_running_loop()

    result = await loop.getaddrinfo(
        parsed.hostname,
        parsed.port,
        type=socket.SOCK_STREAM
    )

    print("\nASYNC DNS SUCCESSFUL!")
    print(result)

asyncio.run(test_dns())