<table>
  <tr>
    <td width="120">
      <img src="./assets/icon.png" alt="Icon">
    </td>
    <td>
      <h1>TapLauncher</h1>
      <p>
        Digging for more information...
      </p>
    </td>
  </tr>
</table>

# There's no stable branch because this project is still under development. But you can try the alpha version that higher than v0.1.0a0 (stable in most time)

## How to use?

#### Below are the project dependencies. Install them before use the launcher.

* `git` : [Website](https://git-scm.com/)
* `uv` : [Install Guide](https://docs.astral.sh/uv/getting-started/installation/)
* `python` : [Website](https://python.org) (Version 3.12 or above)

### Installation

1. Clone the project :
> [!IMPORTANT]
> The argument "--recurse-submodules" is required to clone the submodules.
```bash
git clone --recurse-submodules https://repo.weispace.net/wei/Launcher.git TapLauncher
cd TapLauncher
```

2. Sync required packages :
```bash
uv sync
```

macOS 27 and later require PySide6 >= 6.12.0. Startup and macOS builds
check this requirement before loading Qt. To upgrade an older locked version:
```bash
uv lock --upgrade-package 'pyside6>=6.12.0'
uv sync
```

3. Run the launcher
> The launcher provide `--work-dir` argument to change the working directory. (If not provided, the launcher will use the application directory)
```bash
uv run python main.py
uv run python main.py --work-dir path_to_work_dir # With custom working directory
```

#### Extra: Update the project
> [!IMPORTANT]
> Remember to update the submodules. Launcher may not work properly if you forget to update them.
```bash
git pull
git submodule update --init --recursive
```

### Build the project

1. Install `uv` and sync the project with `uv sync`.
2. Install platform-specific dependencies:
   - macOS: Install Xcode Command Line Tools (`xcode-select --install`)
   - Windows: MSVC Build Tools (https://visualstudio.microsoft.com/downloads/) or MinGW (https://www.mingw.org/)
   - Linux: Install GCC and `patchelf` using your distribution's package manager.
3. Build from source
   - macOS: use `./build_macos.sh`.
   - Windows: use `.\build_windows.ps1`.
   - Linux: use `./build_linux.sh`.
4. Check the `build` directory for the launcher executable. All files should be put in `build/TapLauncher`
   (On macOS is `build/TapLauncher.app/`).

### Themes

You can customize the appearance of the launcher by adding a new theme to the `data/themes` under working directory.
Its `palette.toml` defines colors, and `styles/*.qss` customizes individual pages.
To create a variant, create a folder to `<work-dir>/data/themes/<your-theme-id>` and edit its `theme.toml`, palette,
and QSS files. Restart the launcher to discover the new theme. You can copy the built-in theme folder as the reference.
Missing QSS files use the default styles. See the [custom theme guide](resources/themes/README.md) for details.

### Internal Plugins

Launcher provides three default plugins, `PrettyLog`, `OfflineSupport` and `Modrinth Client`.

#### PrettyLog

A plugin that provides a pretty log viewer. Default log output is just plain text with no colors.
This plugin categorizes the client log output to multiple log categories and gives them different colors.

#### OfflineSupport

> [!IMPORTANT]
> We will not give user that did not have a valid copy of the Minecraft. Because it **will break** the EULA. 
> The plugin will check if there is a Microsoft account is existing in the account list. And you **should
> not** bypass this feature due to any reason.

Brining offline support to the launcher.

#### Modrinth Client

Download mods, resource packs, and more types of projects from Modrinth in Launcher.

## Screenshots

A quick look at the launcher's main pages and profile workflow.

### Home

The launcher's home page.

![Home page](assets/screenshots/homepage.png)

### Create a profile

Set up a new game profile.

![Create a profile](assets/screenshots/create_profile.png)

### Manage profiles

View and configure your game profiles.

![Manage profiles](assets/screenshots/manage_profile.png)

### Launch a profile

Start the game with your selected profile.

![Launch a profile](assets/screenshots/launch_profile.png)

### Accounts

Manage your Minecraft accounts.

![Account page](assets/screenshots/account_page_001.png)

### Settings

Customize launcher preferences.

![Settings page](assets/screenshots/settings_page_001.png)

### Plugins

Configure plugin support in the launcher settings.

![Plugin settings](assets/screenshots/settings_plugin_support.png)

## Troubleshooting
#### Unable to log in Microsoft account. Launcher throw error "Signing in to Minecraft services failed (HTTP 403). This account is not allowed to complete this step. Check Xbox privacy settings and account restrictions. Or check the client id has authorized to use Minecraft API."

Now this launcher has registered to Minecraft API. If you use custom client ID. Please make sure
 it is valid and registered to the API system (If not, see [this](https://forms.cloud.microsoft/Pages/ResponsePage.aspx?id=v4j5cvGGr0GRqy180BHbR-ajEQ1td1ROpz00KtS8Gd5UNVpPTkVLNFVROVQxNkdRMEtXVjNQQjdXVC4u))

### Missing Python packages (`ModuleNotFoundError`)

Run `uv sync` from the project directory, then start the launcher with `uv run python main.py`.
This uses the project's environment instead of a separate system Python installation.
If the same module is still missing, include its name and the full traceback when reporting the issue.

### Invalid working directory or permission errors

If you see `Specified work directory "..." does not exist or is not a directory`, create the directory first.
Use a directory that your account can write to, and quote paths containing spaces:

```bash
uv run python main.py --work-dir "path to an existing directory"
```

For `PermissionError`, `Unable to save version manifest`, or `Unable to save profile`, check the permissions
and available disk space for the working directory and any custom game directory.

### Login session expired (`HTTP 401`)

For `Authentication failed. Session may expire.` or a message saying the login session is invalid or expired,
sign in again from the account page and retry. If signing in still fails, check the accompanying server message.
For `HTTP 429`, wait before retrying; repeated login attempts can keep hitting the service's request limit.

### Xbox account errors (`XErr`)

The launcher displays an Xbox error code when the account needs additional setup:

| Error code | Suggested action |
| --- | --- |
| `2148916233` | Sign in to Xbox and create an Xbox profile, then retry. |
| `2148916235` | Check whether Xbox Live is available for the account's country or region. |
| `2148916236` / `2148916237` | Complete the adult or age verification requested on the Xbox website. |
| `2148916238` | Ask an adult to add the child account to a Microsoft family and allow Xbox access. |

### Connection, manifest, or download failures

For `Unable to fetch version manifest`, `Unable to fetch asset manifest`, `Some files failed to download`,
or authentication connection/time-out errors:

1. Check your internet connection and whether your proxy or firewall permits the launcher to connect.
2. Retry later if the remote service is temporarily unavailable.
3. If downloads or saves still fail, check available disk space and write permissions.
4. For a file hash mismatch, retry the download. If it repeats, include the affected file path and error details
   when reporting the issue.

### Java runtime missing or no longer available

For `No compatible Java runtime found (required major version: ...)` or
`No Java executable found for major version ...`, install or register a Java runtime matching the major version
shown in the error using the launcher's Java settings. A different major version may not satisfy the requirement.
If you see `Some runtimes are no longer available after last check`, check whether Java was moved or removed,
then refresh the runtime list or register its new executable path.

Links for available Java runtimes provider: 
- [Oracle](https://www.java.com/download/)
- [Eclipse Temurin](https://adoptium.net/)
- [Azul Zulu](https://www.azul.com/downloads/)
- [Microsoft Build of OpenJDK](https://www.microsoft.com/openjdk)

### No profile selected or profile data cannot be loaded

For `There is no profile is selected. Please create one first.`, create a profile and select it before launching.
For `Unable to load profile` or a missing profile-key error, back up the profile data before attempting repairs.
Try creating a separate profile for the same game version to check whether the problem is limited to the original profile.

### Account avatar shows Steve or Alex instead of a custom skin

The launcher downloads account avatars from MCHeads and caches them locally. A cached default avatar can remain visible
even after you change your skin. Wait a few minutes, then open the account page and click **Refresh avatar cache**
 to download the avatars again. If the problem persists, check the launcher log for avatar download errors.

### Game closes immediately after launch

Check the Minecraft Log window for the error preceding the exit message. An exit code alone does not identify the cause.
If you changed the profile's Java arguments, try restoring those arguments to their previous values.
For a modded profile, try a separate vanilla profile for the same Minecraft version to help isolate the failure.

You may need to dump the full Minecraft Log via the "Save Log" button in the Launcher Log View window. (The client
crash reporter sometimes catches unnecessary logs or cuts off the full error report)

### Apple Silicon Mac Support

For current versions of the launcher, the issue is **impossible to resolve**.

The first Minecraft version that supports Apple Silicon Mac is 1.19. The older versions may crash or behave unexpectedly
when running on Apple Silicon Mac. Even if you have Rosetta 2 installed, the experience may be suboptimal, even encountering
inverted colors screen issue (see [this](https://www.reddit.com/r/Minecraft/comments/11p9ovm/minecraft_renders_with_inverted_colors_on_apple/))
### Collecting debug information

Run the launcher from a terminal with debug logging enabled:

```bash
uv run python main.py --debug --work-dir "path to an existing directory"
```

Use the same working directory as the failing session so that the launcher loads the same data.
When reporting a problem, include the launcher version, operating system, Minecraft version, steps to reproduce,
and the relevant terminal output or Minecraft Log messages. Remove any sensitive information such as access tokens,
refresh tokens, and sign-in codes before sharing logs.

## Misc

### TODO

- [X] Add support for installing Forge/Neoforge (even Quilt) mod loader.
- [X] Add a simple plugin system, allows customizing launcher behavior such as adding a new page or button.
- [ ] Design the home page.
- [X] Add more custom settings.
- [ ] Add a usage guide.
- [X] Add download mod from third party website support.
- [ ] Design a new icon to replace the current one (looks horrible).

