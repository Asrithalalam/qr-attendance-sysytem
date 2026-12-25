import os
from dotenv import load_dotenv
from urllib.parse import urlparse

# Load environment variables from .env
load_dotenv()

# Get database URL
DATABASE_URL = os.getenv("DATABASE_URL")

# Check whether database URL exists
if not DATABASE_URL:
    raise ValueError("DATABASE_URL is not configured")

parsed = urlparse(DATABASE_URL)

print("Loaded database host:", parsed.hostname)
print("Loaded database port:", parsed.port)
print("Loaded database name:", parsed.path)

