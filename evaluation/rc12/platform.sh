# Sourced by both launchers. Select only the platform and image from RESULTS.md.
case "$(docker info --format '{{.OSType}}/{{.Architecture}}')" in
  linux/aarch64|linux/arm64)
    platform=linux/arm64
    rc12=sha256:f5ce48c2f0fdde7c626af3d8e77eaeefef7bed2c2f5bbc716eb6751764178092 ;;
  linux/x86_64|linux/amd64)
    platform=linux/amd64
    rc12=sha256:d53f4d4de5399f1bdfbdab76b9dd60d9e630b19bf312094b0a73c0000666d3a0 ;;
  *) echo 'Requires a local Linux ARM64 or AMD64 Docker engine' >&2; exit 1 ;;
esac
config="${XDG_CONFIG_HOME:-$HOME/.config}/nautilus-rc12"
private_input() {
  local f=$1
  [[ -f "$f" && -O "$f" && ! -L "$f" ]] || return 1
  case "$(uname -s)" in
    Darwin) [[ $(stat -f %Lp "$f") == 600 && $(stat -f %z "$f") -le 4096 ]] ;;
    Linux)  [[ $(stat -c %a "$f") == 600 && $(stat -c %s "$f") -le 4096 ]] ;;
    *) return 1 ;;
  esac
}
