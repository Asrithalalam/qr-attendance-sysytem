import socket

host = "aws-0-eu-central-1.pooler.supabase.com"
port = 6543

try:
    result = socket.getaddrinfo(
        host,
        port,
        type=socket.SOCK_STREAM
    )

    print("Python DNS resolution successful!")

    for item in result:
        print("Resolved address:", item[4])

except Exception as e:
    print("Python DNS resolution failed!")
    print("Error:", repr(e))
    