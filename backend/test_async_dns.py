
import asyncio
import socket

async def main():
    host = "aws-0-eu-central-1.pooler.supabase.com"

    try:
        result = await asyncio.get_running_loop().getaddrinfo(
            host,
            6543,
            family=socket.AF_INET,
            type=socket.SOCK_STREAM
        )

        print("ASYNC DNS SUCCESSFUL!")
        for item in result:
            print(item[4])

    except Exception as e:
        print("ASYNC DNS FAILED!")
        print(type(e).__name__, repr(e))

asyncio.run(main())
