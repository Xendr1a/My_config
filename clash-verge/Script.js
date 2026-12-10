// Global DNS enforcement for all profiles (replaces Verge's per-profile GUI DNS override
// so subscription updates never silently revert DNS to plaintext or drop fake-ip-filter).
function main(config, profileName) {
  const dns = config.dns || (config.dns = {});
  dns.enable = true;
  dns["use-hosts"] = true;
  dns.listen = "127.0.0.1:53";
  dns.ipv6 = false;
  dns["enhanced-mode"] = "fake-ip";
  dns["fake-ip-range"] = "198.18.0.1/16";
  dns["fake-ip-filter"] = [
    "+.lan",
    "+.local",
    "+.localdomain",
    "+.localhost",
    "+.home.arpa",
    "+.example",
    "+.invalid",
    "+.test",
    "+.msftconnecttest.com",
    "+.msftncsi.com",
    "localhost.ptlogin2.qq.com",
    "time.*.com",
    "time1.*.com",
    "time.*.gov",
    "time.*.edu.cn",
    "ntp.*.com",
    "ntp1.*.com",
    "time.*.apple.com",
    "*.time.edu.cn",
    "*.ntp.org.cn",
    "+.pool.ntp.org",
    "time1.cloud.tencent.com",
    "+.stun.*.*",
    "+.stun.*.*.*",
    "+.stun.*.*.*.*",
    "+.stun.*.*.*.*.*",
    "+.n.n.srv.nintendo.net",
    "+.s.npln.srv.nintendo.net",
    "+.u.npln.srv.nintendo.net",
    "xbox.*.microsoft.com",
    "xbox.*.*.microsoft.com",
    "*.xboxlive.com",
    "*.*.xboxlive.com",
    "*.ipv6.microsoft.com",
    "teredo.*.*",
    "teredo.*.*.*",
    "lens.l.google.com",
    "*.mcdn.bilivideo.cn"
  ];
  dns["default-nameserver"] = ["tls://223.5.5.5"];
  dns.nameserver = [
    "https://1.1.1.1/dns-query#RULES",
    "https://8.8.8.8/dns-query#RULES"
  ];
  dns["nameserver-policy"] = Object.assign({}, dns["nameserver-policy"], {
    "geosite:cn": [
      "https://223.5.5.5/dns-query#DIRECT",
      "https://1.12.12.12/dns-query#DIRECT"
    ]
  });
  dns["proxy-server-nameserver"] = [
    "https://223.5.5.5/dns-query",
    "https://1.12.12.12/dns-query",
    "https://dns.alidns.com/dns-query",
    "https://doh.pub/dns-query"
  ];
  delete dns["proxy-server-nameserver-policy"];
  dns["direct-nameserver"] = ["https://223.5.5.5/dns-query#DIRECT"];
  delete dns.fallback;
  delete dns["fallback-filter"];
  dns["respect-rules"] = true;
  dns["prefer-h3"] = false;
  return config;
}
