# Minecraft Core Library 

Libraries for developing Python tools or applications for Minecraft.

**This library does not relate to Mojang Studios and Microsoft.**

## How to use

1. Clone this repository.
2. Install the required dependencies using `pip` or `uv`.
3. Use the library in your project.

### Example(s)

Microsoft Authentication
```python
import sys
import logging
from minecraft_core_lib.game.authentication import (get_device_code,
    get_microsoft_token, get_xbox_token_and_user_hash, get_xsts_token, get_xbox_xuid, get_minecraft_access_token)


logger = logging.getLogger(__name__)

def cancel():
    logger.info("Login cancelled")
    sys.exit()
    
cancelled = False

CLIENT_ID = "71d714ea-53d7-49fb-bc2b-dca76c22b2c6" # Change this to your app client id

# Get device code
device_code, device = get_device_code(CLIENT_ID)

# Get Microsoft token
# When call get_microsoft_token, the function will keep running until the authentication process is completed or
# the user cancels the login process (the device code expired also causes login cancellation)
microsoft_access_token, refresh_token, microsoft = get_microsoft_token(
    CLIENT_ID,
    device_code,
    interval=device.get("interval", 5),
    expires_in=device.get("expires_in", 900),
    cancelled=lambda: cancelled,
)

# Get xbox token and user hash
xbox_token, user_hash, _ = get_xbox_token_and_user_hash(microsoft_access_token)

# Get xsts token
xsts_token, xsts_data = get_xsts_token(xbox_token)

# Get xuid (optional)
# xuid = get_xbox_xuid(xbox_token, user_hash, xsts_data)

minecraft_access_token, minecraft = get_minecraft_access_token(user_hash, xsts_token)

# Do something that uses access token below...
```

## Applications or Tools that use this library

- **TapLauncher**: [Website](https://repo.weispace.net/wei/Launcher)


