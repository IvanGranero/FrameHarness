# Setting up packet capture

FrameHarness only listens. It runs Wireshark's `dumpcap`, which holds the capture permission, so neither FrameHarness
nor your Python interpreter needs root or capabilities. **Do not run FrameHarness as root.**

On Debian, Ubuntu and Kali:

```sh
sudo apt install wireshark-common
sudo dpkg-reconfigure wireshark-common   # answer "Yes": members of group "wireshark" may capture
sudo usermod -aG wireshark "$USER"       # then log out and in again
```

Check with `dumpcap -D` and then `dumpcap -i <interface> -c 1 -w /tmp/one.pcapng`.

Everyone in the `wireshark` group can read all traffic on the machine's interfaces.

The newest 200,000 frames of a live capture are kept. Stop the capture and export the dataset to `.pcap` or
`.pcapng` to keep them. A capture dataset cannot be replayed by an exported script; a saved file can.
