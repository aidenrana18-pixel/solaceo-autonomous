# Run Solaceo Autonomous on an Oracle Cloud free VM

This runs the continuous loop on an Oracle Cloud **Always Free** Ampere VM with a local
model (Ollama, `qwen3:4b`). No API keys, no per-call cost, and the Mac can be off.

What stays the same: the model only drafts proposals, `policy.json` and preflight decide
what runs, the kill switch stops it, and the VM never commits or pushes. You fetch its
results, review them and commit them yourself.

## 1. Create the VM (about 15 minutes, once)

1. Sign up at <https://www.oracle.com/cloud/free/>. Oracle asks for a card to check
   identity; Always Free resources are not charged. Pick a home region near you
   (for example Australia East (Sydney)). It cannot be changed later.
2. In the console: **Compute > Instances > Create instance**.
   - **Image:** Canonical Ubuntu 24.04.
   - **Shape:** Ampere `VM.Standard.A1.Flex`, **2 OCPUs, 12 GB memory** (the whole free allowance).
   - **SSH keys:** upload your Mac's public key (`~/.ssh/id_ed25519.pub`; create one
     with `ssh-keygen -t ed25519` if you don't have it).
   - Leave networking at the defaults. Do not open any ports besides SSH.
   - If you get "Out of capacity", try another availability domain or try again later.
3. Note the instance's public IP.

## 2. Install (about 20 minutes, mostly downloads)

From the repo checkout on your Mac:

```
scp deploy/oracle/setup.sh ubuntu@<vm-ip>:
ssh ubuntu@<vm-ip> sudo bash setup.sh
```

The first run prints a **deploy key**. Add it on GitHub under the repo's
**Settings > Deploy keys > Add deploy key**, with *Allow write access* **unticked**, so the
VM can read the repo but never push. Then run the same `ssh ... sudo bash setup.sh` again.
It installs Ollama, pulls the model, installs the code and the pinned MiniLM model, and
ends with a check that the model is ready.

## 3. Start it

```
ssh ubuntu@<vm-ip>
sudo nano /etc/solaceo/continuous.env      # goal, dataset, interval, model
sudo systemctl enable --now solaceo-continuous
journalctl -fu solaceo-continuous          # one JSON line per cycle
```

The service runs as an unprivileged `solaceo` user with no network except Ollama on the
same machine, and can write only the registry and run records.

## Stop it

```
ssh ubuntu@<vm-ip> sudo touch /var/lib/solaceo-kernel/STOP_CANDIDATE_EXECUTION   # kill switch
ssh ubuntu@<vm-ip> sudo systemctl stop solaceo-continuous                        # or just stop it
```

The runner checks the kill switch before every cycle and every 5 seconds while waiting.
The runner cannot remove the switch. Delete the file (`sudo rm ...`) and
`sudo systemctl start solaceo-continuous` to resume.

It also stops by itself, and is not restarted, when every approved operation has been tried
on the dataset (a human has to implement and approve the next one) or after 3 failed
cycles in a row. `journalctl -u solaceo-continuous` shows why.

## Get the results

On your Mac, from the repo checkout:

```
bash deploy/oracle/fetch_results.sh ubuntu@<vm-ip>
git diff --stat            # review the new runs
git add src/solaceo_autonomous/registry.jsonl src/solaceo_autonomous/runs && git commit && git push
```

The registry is a hash chain, so **record cycles in one place only** once the VM is
running. `fetch_results.sh` refuses to copy if the VM's registry does not extend yours.

## Update the code on the VM

After you merge new code (for example a newly approved operation):

```
ssh ubuntu@<vm-ip> sudo bash /opt/solaceo/app/deploy/oracle/update.sh
ssh ubuntu@<vm-ip> sudo systemctl start solaceo-continuous
```

`update.sh` refuses if the VM has results you have not fetched and pushed yet.

## Good to know

- **Speed:** on 2 ARM cores a proposal takes a few minutes. That is fine for hourly cycles.
- **Idle reclaim:** Oracle may reclaim an Always Free instance that is idle (CPU, network
  and memory all under 20% for 7 days). Setup keeps the model loaded in memory, which
  keeps memory use above that line.
- **Limits:** Always Free Ampere A1 is 2 OCPUs and 12 GB in total per account (cut from
  4/24 in June 2026). Creating more than that makes Oracle disable the instances.
- **Model:** `qwen3:4b` by default. `qwen3:8b` fits in 12 GB but is about twice as slow.
  Change `SOLACEO_LOCAL_MODEL`, run `sudo ollama pull <model>`, restart the service.
