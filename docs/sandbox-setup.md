# Setting up the code sandbox

The Python the model writes (`run_python`, and Investigate) runs in a [bubblewrap](https://github.com/containers/bubblewrap)
sandbox: no network, none of your files or environment variables, and only copies of the datasets it names.
Without it, chat refuses to run code, and Investigate asks you before **every** script and runs it with your own
permissions.

## 1. Install bubblewrap

```sh
sudo apt install bubblewrap
```

## 2. Check that it can build a sandbox

From the same terminal you start FrameHarness from:

```sh
python -c "from pyharness.sandbox import Sandbox; s = Sandbox.detect(); print(s.available, s.reason)"
```

`True` followed by nothing means it works. Anything else prints the reason.

## If it says `bwrap: loopback: Failed RTM_NEWADDR: Operation not permitted`

Ubuntu 24.04 and later restrict programs that create user namespaces, which bubblewrap needs. A program may do so only
if an AppArmor profile allows it. Some programs, such as VS Code, have one, so the sandbox can work in VS Code's
terminal and fail in another terminal. You can check with `sysctl kernel.apparmor_restrict_unprivileged_userns`
(`1` means the restriction is on).

The narrow fix is to allow only bubblewrap. Create `/etc/apparmor.d/bwrap`:

```
abi <abi/4.0>,
include <tunables/global>

profile bwrap /usr/bin/bwrap flags=(unconfined) {
  userns,
  include if exists <local/bwrap>
}
```

and load it:

```sh
sudo apparmor_parser -r /etc/apparmor.d/bwrap
```

Then run the check from step 2 again. This lets any program run through `/usr/bin/bwrap` create user namespaces.

**Not verified:** this profile has not been tested by the author of this file, and the file layout can differ between
Ubuntu releases. Ubuntu may also ship a profile of its own for bubblewrap; if `ls /etc/apparmor.d | grep -i bwrap`
shows one, prefer loading that.

## Other ways

- Start FrameHarness from VS Code's terminal, if that is where it works (`Sandbox.detect()` there prints `True`).
- Turning the restriction off for every program (`sudo sysctl kernel.apparmor_restrict_unprivileged_userns=0`) also
  works, but it weakens the whole machine and is not recommended.
- With no sandbox, Investigate still works: it shows each script in a red card, and you read and approve it. The script
  then runs with your permissions and sees your environment variables, an API key among them.
