#!/bin/sh
# 通信の制限をかけてから、権限をすべて捨てて Claude Code を動かす。途中で失敗したら起動しない。
set -eu
host=$(getent ahostsv4 host.docker.internal | awk 'NR==1{print $1}')
[ -n "$host" ] || { echo "ホストの住所が分かりません" >&2; exit 1; }

iptables -A OUTPUT -o lo -j ACCEPT
iptables -A OUTPUT -m conntrack --ctstate ESTABLISHED,RELATED -j ACCEPT
# 名前の問い合わせ
for dns in $(awk '$1=="nameserver" && $2 !~ /:/ {print $2}' /etc/resolv.conf); do
  iptables -A OUTPUT -d "$dns" -p udp --dport 53 -j ACCEPT
  iptables -A OUTPUT -d "$dns" -p tcp --dport 53 -j ACCEPT
done
# このPCへは、中継役だけが、モデルの窓口にだけつなげる
iptables -A OUTPUT -d "$host" -p tcp --dport "$LLM_PORT" -m owner --uid-owner relay -j ACCEPT
# このPCのほかの窓口、家庭内の機器、ほかのコンテナへは出さない
for net in 0.0.0.0/8 10.0.0.0/8 100.64.0.0/10 169.254.0.0/16 172.16.0.0/12 192.168.0.0/16 198.18.0.0/15 224.0.0.0/3; do
  iptables -A OUTPUT -d "$net" -j REJECT
done
# 中継役がインターネットへ出る用事はない
iptables -A OUTPUT -m owner --uid-owner relay -j REJECT
# IPv6 は使わせない。設定できないときは、IPv6 自体がないことを確かめる
if ! { ip6tables -A OUTPUT -o lo -j ACCEPT && ip6tables -P OUTPUT DROP; } 2>/dev/null; then
  if grep -qv ' lo$' /proc/net/if_inet6 2>/dev/null; then echo "IPv6 を止められません" >&2; exit 1; fi
fi

# 入ってくるのは、このPCからブラウザの画面を見る窓口だけ。ほかのコンテナからは受けない
gw=$(python3 -c 'import socket;print(next(socket.inet_ntoa(bytes.fromhex(f[2])[::-1]) for f in map(str.split,open("/proc/net/route")) if f[1]=="00000000"))')
iptables -A INPUT -i lo -j ACCEPT
iptables -A INPUT -m conntrack --ctstate ESTABLISHED,RELATED -j ACCEPT
iptables -A INPUT -s "$gw" -p tcp --dport 9223 -j ACCEPT
iptables -A INPUT -j DROP

drop="--clear-groups --bounding-set=-all --inh-caps=-all --no-new-privs"
# モデルのサーバーは 127.0.0.1 あての問い合わせにしか答えないので、中で受けて渡す
setpriv --reuid=relay --regid=relay $drop socat "TCP-LISTEN:$LLM_PORT,bind=127.0.0.1,fork,reuseaddr" "TCP:$host:$LLM_PORT" 2>/dev/null &
export HOME=/home/node
exec setpriv --reuid=node --regid=node $drop "$@"
