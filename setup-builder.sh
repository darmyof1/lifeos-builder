#!/usr/bin/env bash
# Run once on the VM:  sudo bash setup-builder.sh
# Makes a separate Linux user "builder" for the pilot. Touches nothing of LifeOS. Safe to run again.
set -euo pipefail
cd /
U=builder; H=/home/$U; REPO=darmyof1/lifeos-builder
[ "$(id -u)" = 0 ] || { echo "Run it with sudo."; exit 1; }
OWNER="${SUDO_USER:-}"
[ -n "$OWNER" ] && [ "$OWNER" != root ] || { echo "Run it with sudo from your normal user, not as root."; exit 1; }
OH="$(getent passwd "$OWNER" | cut -d: -f6)"
as() { sudo -u "$U" -H "$@"; }

echo "1. Programs"
need=(); for p in bubblewrap git curl python3 openssh-client; do dpkg -s "$p" >/dev/null 2>&1 || need+=("$p"); done
if [ ${#need[@]} -gt 0 ]; then
  export NEEDRESTART_SUSPEND=1 DEBIAN_FRONTEND=noninteractive   # no service is restarted
  apt-get update -qq; apt-get install -y -qq --no-upgrade --no-install-recommends "${need[@]}" >/dev/null
fi
echo "   ok"

echo "2. User"
id "$U" >/dev/null 2>&1 || useradd -m -s /bin/bash "$U"
chmod 700 "$H"
if id -nG "$U" | tr ' ' '\n' | grep -qxE 'sudo|admin|docker|lxd|adm'; then echo "   STOP: $U has too many rights."; exit 1; fi
if as test -r "$OH" || as test -x "$OH"; then
  echo "   STOP: $U could look into your home folder. Nothing was changed there. Send this line to the planning chat."; exit 1
fi
echo "   ok: $U has no admin rights and cannot open your home folder"

echo "3. Closed box for each build"
box() { as bwrap --ro-bind / / --dev /dev --proc /proc --unshare-pid true 2>/dev/null; }
if ! box; then
  if [ ! -e /etc/apparmor.d/bwrap ]; then
    cat > /etc/apparmor.d/bwrap <<'P'
abi <abi/4.0>,
include <tunables/global>

profile bwrap /usr/bin/bwrap flags=(unconfined) {
  userns,
  include if exists <local/bwrap>
}
P
    apparmor_parser -r /etc/apparmor.d/bwrap
  fi
  box || { echo "   STOP: the closed box does not start. Send this line to the planning chat."; exit 1; }
fi
echo "   ok"

echo "4. Claude Code for $U"
as test -x "$H/.local/bin/claude" || as bash -c 'cd ~ && curl -fsSL https://claude.ai/install.sh | bash >/dev/null'
as "$H/.local/bin/claude" --version

echo "5. Repo and key"
as mkdir -p "$H/.ssh"; as chmod 700 "$H/.ssh"
as test -f "$H/.ssh/id_ed25519" || as ssh-keygen -q -t ed25519 -N "" -C "lifeos-builder on the VM" -f "$H/.ssh/id_ed25519"
as test -f "$H/.ssh/config" || as bash -c 'printf "Host github.com\n  StrictHostKeyChecking accept-new\n" > ~/.ssh/config && chmod 600 ~/.ssh/config'
as test -d "$H/lifeos-builder" || as git clone -q "https://github.com/$REPO.git" "$H/lifeos-builder"
as git -C "$H/lifeos-builder" remote set-url --push origin "git@github.com:$REPO.git"
echo "   ok"
echo
echo "Add this line on GitHub: lifeos-builder > Settings > Deploy keys > Add deploy key. Tick 'Allow write access'."
echo "It opens only this one repo, and it is not secret."
echo
as cat "$H/.ssh/id_ed25519.pub"
