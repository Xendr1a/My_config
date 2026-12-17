// Global Clash Verge Rev override script (airport-agnostic).
// Enforces encrypted DNS (preserving airport GeoDNS DoH policies), unified proxy groups,
// and modern GEOSITE/GEOIP routing rules tailored for campus network + AI + ad-blocking.
function main(config, profileName) {
  // 1. DNS hardening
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
    "+.market.xiaomi.com",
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
  dns["default-nameserver"] = [
    "https://223.5.5.5/dns-query",
    "https://1.12.12.12/dns-query",
    "tls://223.5.5.5"
  ];
  dns.nameserver = [
    "https://1.1.1.1/dns-query#RULES",
    "https://8.8.8.8/dns-query#RULES"
  ];

  // Preserve subscription-provided encrypted DNS policies for proxy server domains
  // (e.g. airport GeoDNS DoH for domestic relay entry scheduling) by moving them into
  // proxy-server-nameserver-policy with #DIRECT so proxy-server-nameserver does not bypass them.
  const allProxies = Array.isArray(config.proxies) ? config.proxies : [];
  const proxyHosts = new Set(
    allProxies
      .map(p => (p && typeof p.server === "string" ? p.server.trim().toLowerCase() : ""))
      .filter(s => s && !/^(\d+\.){3}\d+$/.test(s) && !s.includes(":"))
  );
  const matchesProxyHost = pattern => {
    for (const raw of String(pattern).split(",")) {
      const p = raw.trim().toLowerCase();
      if (!p || p.startsWith("geosite:") || p.startsWith("rule-set:")) continue;
      for (const host of proxyHosts) {
        if (p.startsWith("+.")) {
          const base = p.slice(2);
          if (host === base || host.endsWith("." + base)) return true;
        } else if (p.startsWith("*.")) {
          if (host.endsWith("." + p.slice(2))) return true;
        } else if (p.startsWith(".")) {
          if (host.endsWith(p)) return true;
        } else if (host === p) {
          return true;
        }
      }
    }
    return false;
  };
  const toDirectEncrypted = val => {
    const list = Array.isArray(val) ? val : typeof val === "string" ? [val] : [];
    return list
      .filter(s => typeof s === "string" && /^(https|tls|quic|h3):\/\//i.test(s.trim()))
      .map(s => {
        const u = s.trim();
        return u.includes("#") ? u : u + "#DIRECT";
      });
  };

  const domesticDoH = [
    "https://223.5.5.5/dns-query#DIRECT",
    "https://1.12.12.12/dns-query#DIRECT"
  ];

  const proxyPolicy = {};
  for (const source of [dns["proxy-server-nameserver-policy"], dns["nameserver-policy"]]) {
    if (!source || typeof source !== "object") continue;
    for (const [key, val] of Object.entries(source)) {
      if (!matchesProxyHost(key)) continue;
      const servers = toDirectEncrypted(val);
      if (servers.length) {
        proxyPolicy[key] = servers;
      }
    }
  }

  dns["nameserver-policy"] = {
    "geosite:private": ["system"],
    "+.msftconnecttest.com,+.msftncsi.com": domesticDoH.slice(),
    "geosite:cn": domesticDoH.slice()
  };
  dns["proxy-server-nameserver"] = [
    "https://223.5.5.5/dns-query",
    "https://1.12.12.12/dns-query",
    "https://dns.alidns.com/dns-query",
    "https://doh.pub/dns-query"
  ];
  if (Object.keys(proxyPolicy).length > 0) {
    dns["proxy-server-nameserver-policy"] = proxyPolicy;
  } else {
    delete dns["proxy-server-nameserver-policy"];
  }
  dns["direct-nameserver"] = domesticDoH.slice();
  delete dns.fallback;
  delete dns["fallback-filter"];
  dns["respect-rules"] = true;
  dns["prefer-h3"] = false;

  // 2. Proxy filtering & unified proxy-groups
  const infoNameRe = /^(?:\*官网|剩余流量|套餐到期|距离下次重置|建议[:：]|防丢失官网|放丢失官网|官网|到期|流量|重置|套餐|更新|优惠|通知|公告|客服|群组|频道|网址|\d+点至\d+点|少于\d+个节点)/i;
  const ipv6OnlyRe = /(?:^|[\s|丨「\[【(])(?:ipv6|v6)(?:$|[\s|丨」\]】)【\[(])/i;
  const iplcRe = /IPLC|IEPL/i;
  const getMultiplier = name => {
    const m = name.match(/(?:[·【\[\s×xX*]|^)(\d+(?:\.\d+)?)\s*[xX倍]/);
    return m ? parseFloat(m[1]) : 1;
  };
  const isInfoProxy = p => {
    if (!p || typeof p.name !== "string" || !p.name.trim()) return true;
    const server = typeof p.server === "string" ? p.server.trim().toLowerCase() : "";
    if (server === "127.0.0.1" || server === "0.0.0.0" || server === "localhost") return true;
    return infoNameRe.test(p.name.trim());
  };

  const cleanProxies = allProxies.filter(p => !isInfoProxy(p));
  const cleanNames = [...new Set(cleanProxies.map(p => p.name))];
  if (!cleanNames.length) return config;

  // Keep only non-IPv6-only nodes for auto-selection pools (dns.ipv6 is false).
  const v4Names = cleanNames.filter(n => !ipv6OnlyRe.test(n));
  const poolBase = v4Names.length ? v4Names : cleanNames;

  const regionDefs = [
    { name: "🇭🇰 香港节点", re: /香港|HK|Hong\s*Kong|🇭🇰/i },
    { name: "🇯🇵 日本节点", re: /(?!.*(?:新加坡|狮城|香港|台湾|美国|韩国))(?:日本|东京|大阪|\bJP\b|Japan|🇯🇵)/i },
    { name: "🇸🇬 新加坡节点", re: /新加坡|狮城|坡县|\bSG\b|Singapore|🇸🇬/i },
    { name: "🇹🇼 台湾节点", re: /台湾|台北|Hinet|\bTW\b|Taiwan|🇹🇼/i },
    { name: "🇺🇸 美国节点", re: /美国|洛杉矶|硅谷|圣何塞|西雅图|\bUS\b|United\s*States|LA\d|🇺🇸/i }
  ];

  const isBudgetSafe = name => !iplcRe.test(name) && getMultiplier(name) <= 3;

  const regionalGroups = [];
  const regionalGroupNames = [];
  for (const def of regionDefs) {
    const matchedAll = poolBase.filter(n => def.re.test(n));
    if (!matchedAll.length) continue;
    const matchedSafe = matchedAll.filter(isBudgetSafe);
    const members = matchedSafe.length ? matchedSafe : matchedAll;
    regionalGroups.push({
      name: def.name,
      type: "url-test",
      url: "https://www.gstatic.com/generate_204",
      interval: 300,
      tolerance: 50,
      lazy: true,
      proxies: members
    });
    regionalGroupNames.push(def.name);
  }

  const specialAiNodes = poolBase.filter(n => /AI|IPLC|IEPL|家宽|原生/i.test(n));
  const hasSpecialGroup = specialAiNodes.length > 0;
  if (hasSpecialGroup) {
    regionalGroups.push({
      name: "⚡ 专线 / AI",
      type: "select",
      proxies: specialAiNodes
    });
  }

  const mainstreamRe = /香港|HK|日本|东京|大阪|\bJP\b|新加坡|狮城|\bSG\b|台湾|Hinet|\bTW\b|美国|LA\d|\bUS\b|United\s*States|韩国|\bKR\b/i;
  const autoCandidates = poolBase.filter(n => mainstreamRe.test(n) && isBudgetSafe(n));
  const autoPool = autoCandidates.length ? autoCandidates : poolBase;

  const isHk = n => /香港|HK|Hong\s*Kong|🇭🇰/i.test(n);
  const nonHkGroups = regionalGroupNames.filter(n => n !== "🇭🇰 香港节点");
  // Prioritize US -> JP -> SG -> TW for AI default selection.
  const aiGroupOrder = ["🇺🇸 美国节点", "🇯🇵 日本节点", "🇸🇬 新加坡节点", "🇹🇼 台湾节点"]
    .filter(n => nonHkGroups.includes(n));
  const nonHkAiNodes = poolBase.filter(n => !isHk(n) && /AI|家宽|原生|IPLC|IEPL/i.test(n));
  const nonHkOtherNodes = poolBase.filter(n => !isHk(n) && !nonHkAiNodes.includes(n));
  const hkNodes = poolBase.filter(isHk);

  const uniq = arr => [...new Set(arr.filter(Boolean))];
  const regionAndSpecial = hasSpecialGroup
    ? regionalGroupNames.concat(["⚡ 专线 / AI"])
    : regionalGroupNames;

  const MAIN = "🚀 节点选择";
  const AUTO = "⚡ 自动选择";
  const FALLBACK = "🛟 故障转移";
  const AI = "🤖 AI 服务";
  const GOOGLE = "🌐 Google 服务";
  const MEDIA = "📺 流媒体";
  const TELEGRAM = "📲 Telegram";
  const SOCIAL = "📱 社交媒体";
  const GAMES = "🎮 游戏平台";
  const MICROSOFT = "🪟 Microsoft 服务";
  const APPLE = "🍎 Apple 服务";
  const SCHOLAR = "🎓 学术资源";
  const AD = "🛑 广告拦截";
  const FINAL = "🐟 漏网之鱼";

  config["proxy-groups"] = [
    {
      name: MAIN,
      type: "select",
      proxies: uniq([AUTO, FALLBACK, ...regionAndSpecial, ...cleanNames])
    },
    {
      name: AUTO,
      type: "url-test",
      url: "https://www.gstatic.com/generate_204",
      interval: 300,
      tolerance: 50,
      lazy: true,
      proxies: autoPool
    },
    {
      name: FALLBACK,
      type: "fallback",
      url: "https://www.gstatic.com/generate_204",
      interval: 300,
      lazy: true,
      proxies: autoPool
    },
    {
      name: AI,
      type: "select",
      proxies: uniq([
        ...aiGroupOrder,
        ...(hasSpecialGroup ? ["⚡ 专线 / AI"] : []),
        MAIN,
        ...nonHkAiNodes,
        ...nonHkOtherNodes,
        ...hkNodes
      ])
    },
    {
      name: GOOGLE,
      type: "select",
      proxies: uniq([MAIN, AUTO, ...regionAndSpecial])
    },
    {
      name: MEDIA,
      type: "select",
      proxies: uniq([MAIN, AUTO, ...regionAndSpecial, ...cleanNames])
    },
    {
      name: TELEGRAM,
      type: "select",
      proxies: uniq([MAIN, AUTO, ...regionAndSpecial])
    },
    {
      name: SOCIAL,
      type: "select",
      proxies: uniq([MAIN, AUTO, ...regionAndSpecial])
    },
    {
      name: GAMES,
      type: "select",
      proxies: uniq([MAIN, "DIRECT", ...regionAndSpecial, ...cleanNames])
    },
    {
      name: MICROSOFT,
      type: "select",
      proxies: uniq([MAIN, "DIRECT", ...regionAndSpecial])
    },
    {
      name: APPLE,
      type: "select",
      proxies: uniq(["DIRECT", MAIN, ...regionAndSpecial])
    },
    {
      name: SCHOLAR,
      type: "select",
      proxies: uniq(["DIRECT", MAIN, ...regionAndSpecial])
    },
    {
      name: AD,
      type: "select",
      proxies: ["REJECT", "DIRECT"]
    },
    {
      name: FINAL,
      type: "select",
      proxies: [MAIN, "DIRECT", AUTO]
    },
    ...regionalGroups
  ];

  // 3. Unified modern rules (ordered carefully to prevent shadowing/conflicts)
  config.rules = [
    // DoH pinning: prevent bootstrap loops even if FINAL is switched to DIRECT.
    "IP-CIDR,1.1.1.1/32," + MAIN + ",no-resolve",
    "IP-CIDR,8.8.8.8/32," + MAIN + ",no-resolve",
    "DOMAIN,cloudflare-dns.com," + MAIN,
    "DOMAIN,dns.google," + MAIN,
    "DOMAIN,doh.pub,DIRECT",
    "DOMAIN,dns.alidns.com,DIRECT",
    "IP-CIDR,223.5.5.5/32,DIRECT,no-resolve",
    "IP-CIDR,1.12.12.12/32,DIRECT,no-resolve",
    "IP-CIDR,119.29.29.29/32,DIRECT,no-resolve",

    // Private / LAN / connectivity checks FIRST (never intercepted by keywords or ads).
    "GEOSITE,private,DIRECT",
    "GEOIP,private,DIRECT,no-resolve",
    "DOMAIN-SUFFIX,msftconnecttest.com,DIRECT",
    "DOMAIN-SUFFIX,msftncsi.com,DIRECT",
    "DOMAIN,injections.adguard.org,DIRECT",
    "DOMAIN,local.adguard.org,DIRECT",

    // Ad & tracker blocking (1-click toggleable via AD group).
    "GEOSITE,category-ads-all," + AD,

    // Steam game download CDNs & CN mirrors direct (save proxy bandwidth).
    "DOMAIN,csgo.wmsj.cn,DIRECT",
    "DOMAIN,dota2.wmsj.cn,DIRECT",
    "DOMAIN,wmsjsteam.com,DIRECT",
    "DOMAIN,dl.steam.clngaa.com,DIRECT",
    "DOMAIN,dl.steam.ksyna.com,DIRECT",
    "DOMAIN,st.dl.bscstorage.net,DIRECT",
    "DOMAIN,st.dl.eccdnx.com,DIRECT",
    "DOMAIN,st.dl.pinyuncloud.com,DIRECT",
    "DOMAIN,steampipe.steamcontent.tnkjmec.com,DIRECT",
    "DOMAIN,steampowered.com.8686c.com,DIRECT",
    "DOMAIN,steamstatic.com.8686c.com,DIRECT",
    "DOMAIN,xz.pphimalayanrt.com,DIRECT",
    "DOMAIN-SUFFIX,cm.steampowered.com,DIRECT",
    "DOMAIN-SUFFIX,steamchina.com,DIRECT",
    "DOMAIN-SUFFIX,steamcontent.com,DIRECT",
    "DOMAIN-SUFFIX,steamserver.net,DIRECT",
    "DOMAIN,steamcdn-a.akamaihd.net,DIRECT",

    // AI / LLM services (before Google, Microsoft, and GitHub).
    "GEOSITE,category-ai-!cn," + AI,
    "DOMAIN-SUFFIX,antigravity.google," + AI,
    "DOMAIN,antigravity-cli-auto-updater-974169037036.us-central1.run.app," + AI,
    "DOMAIN-SUFFIX,gemini.google.com," + AI,
    "DOMAIN-SUFFIX,aistudio.google.com," + AI,
    "DOMAIN-SUFFIX,ai.studio," + AI,
    "DOMAIN-SUFFIX,ai.google.dev," + AI,
    "DOMAIN-SUFFIX,makersuite.google.com," + AI,
    "DOMAIN-SUFFIX,deepmind.com," + AI,
    "DOMAIN-SUFFIX,deepmind.google," + AI,
    "DOMAIN-SUFFIX,labs.google," + AI,
    "DOMAIN-SUFFIX,jules.google," + AI,
    "DOMAIN-SUFFIX,generativelanguage.googleapis.com," + AI,
    "DOMAIN-SUFFIX,cloudcode-pa.googleapis.com," + AI,
    "DOMAIN-SUFFIX,cloudaicompanion.googleapis.com," + AI,
    "DOMAIN-SUFFIX,jules.googleapis.com," + AI,
    "DOMAIN-SUFFIX,geller-pa.googleapis.com," + AI,
    "DOMAIN-SUFFIX,proactivebackend-pa.googleapis.com," + AI,
    // Gemini Desktop 本地 Tasks 连接器（gRPC / 附件上传下载）与 Speak-to-Window 语音端点
    // 注：push.clients6.google.com 为 Google 共享上传域，走 AI 组以保持同区可达
    "DOMAIN-SUFFIX,robinfrontend-pa.googleapis.com," + AI,
    "DOMAIN-SUFFIX,speechs3proto2-pa.googleapis.com," + AI,
    "DOMAIN-SUFFIX,contribution.usercontent.google.com," + AI,
    "DOMAIN,push.clients6.google.com," + AI,
    "DOMAIN-SUFFIX,openai.com," + AI,
    "DOMAIN-SUFFIX,chatgpt.com," + AI,
    "DOMAIN-SUFFIX,oaistatic.com," + AI,
    "DOMAIN-SUFFIX,oaiusercontent.com," + AI,
    "DOMAIN-SUFFIX,sora.com," + AI,
    "DOMAIN-SUFFIX,ai.com," + AI,
    "DOMAIN-SUFFIX,chat.com," + AI,
    "DOMAIN-SUFFIX,chatgpt.livekit.cloud," + AI,
    "DOMAIN,openai-api.arkoselabs.com," + AI,
    "DOMAIN-SUFFIX,client-api.arkoselabs.com," + AI,
    "IP-CIDR,24.199.123.28/32," + AI + ",no-resolve",
    "IP-CIDR,64.23.132.171/32," + AI + ",no-resolve",
    "DOMAIN-SUFFIX,anthropic.com," + AI,
    "DOMAIN-SUFFIX,claude.ai," + AI,
    "DOMAIN-SUFFIX,claude.com," + AI,
    "DOMAIN-SUFFIX,clau.de," + AI,
    "DOMAIN-SUFFIX,claudeusercontent.com," + AI,
    "DOMAIN-SUFFIX,claude.app," + AI,
    "DOMAIN-SUFFIX,claude.new," + AI,
    "DOMAIN-SUFFIX,claude.site," + AI,
    "IP-CIDR,160.79.104.0/21," + AI + ",no-resolve",
    "IP-CIDR6,2607:6bc0::/32," + AI + ",no-resolve",
    "DOMAIN-SUFFIX,copilot.microsoft.com," + AI,
    "DOMAIN-SUFFIX,copilot.cloud.microsoft," + AI,
    "DOMAIN-SUFFIX,githubcopilot.com," + AI,
    "DOMAIN,copilot-proxy.githubusercontent.com," + AI,
    "DOMAIN-SUFFIX,cursor.com," + AI,
    "DOMAIN-SUFFIX,cursor.sh," + AI,
    "DOMAIN-SUFFIX,cursor-cdn.com," + AI,
    "DOMAIN-SUFFIX,x.ai," + AI,
    "DOMAIN-SUFFIX,grok.com," + AI,
    "DOMAIN-SUFFIX,perplexity.ai," + AI,
    "DOMAIN-SUFFIX,pplx.ai," + AI,
    "DOMAIN-SUFFIX,poe.com," + AI,
    "DOMAIN-SUFFIX,mistral.ai," + AI,
    "DOMAIN-SUFFIX,groq.com," + AI,
    "DOMAIN-SUFFIX,midjourney.com," + AI,
    "DOMAIN-SUFFIX,suno.ai," + AI,
    "DOMAIN-SUFFIX,suno.com," + AI,
    "DOMAIN-SUFFIX,udio.com," + AI,
    "DOMAIN-SUFFIX,elevenlabs.io," + AI,

    // Streaming media (before Google so YouTube/googlevideo stays in MEDIA).
    "DOMAIN-SUFFIX,bilibili.tv," + MEDIA,
    "GEOSITE,youtube," + MEDIA,
    "GEOSITE,netflix," + MEDIA,
    "GEOIP,netflix," + MEDIA + ",no-resolve",
    "GEOSITE,disney," + MEDIA,
    "GEOSITE,spotify," + MEDIA,
    "GEOSITE,tiktok," + MEDIA,
    "GEOSITE,twitch," + MEDIA,
    "GEOSITE,bahamut," + MEDIA,
    "DOMAIN-SUFFIX,hbo.com," + MEDIA,
    "DOMAIN-SUFFIX,hbomax.com," + MEDIA,
    "DOMAIN-SUFFIX,max.com," + MEDIA,
    "DOMAIN-SUFFIX,primevideo.com," + MEDIA,
    "DOMAIN-SUFFIX,abema.tv," + MEDIA,
    "DOMAIN-SUFFIX,nicovideo.jp," + MEDIA,
    "DOMAIN-SUFFIX,viu.com," + MEDIA,

    // Telegram
    "GEOSITE,telegram," + TELEGRAM,
    "GEOIP,telegram," + TELEGRAM + ",no-resolve",

    // Social media
    "GEOSITE,twitter," + SOCIAL,
    "GEOIP,twitter," + SOCIAL + ",no-resolve",
    "GEOSITE,facebook," + SOCIAL,
    "GEOIP,facebook," + SOCIAL + ",no-resolve",
    "GEOSITE,instagram," + SOCIAL,
    "GEOSITE,reddit," + SOCIAL,
    "GEOSITE,discord," + SOCIAL,
    "GEOSITE,whatsapp," + SOCIAL,

    // Google (before SCHOLAR so scholar.google.* always routes via Google).
    "GEOSITE,google-scholar," + GOOGLE,
    "GEOSITE,google," + GOOGLE,
    "GEOIP,google," + GOOGLE + ",no-resolve",

    // Gaming platforms (before Microsoft so Xbox routes via GAMES).
    "GEOSITE,steam," + GAMES,
    "GEOSITE,epicgames," + GAMES,
    "GEOSITE,blizzard," + GAMES,
    "GEOSITE,nintendo," + GAMES,
    "GEOSITE,playstation," + GAMES,
    "GEOSITE,xbox," + GAMES,
    "DOMAIN-SUFFIX,riotgames.com," + GAMES,
    "DOMAIN-SUFFIX,leagueoflegends.com," + GAMES,

    // GitHub (before Microsoft because geosite:microsoft includes github.com).
    "GEOSITE,github," + MAIN,

    // Apple (unified, no stray proxy overrides).
    "GEOSITE,apple-cn," + APPLE,
    "GEOSITE,apple," + APPLE,
    "IP-CIDR,17.0.0.0/8," + APPLE + ",no-resolve",

    // Microsoft
    "DOMAIN,cn.bing.com,DIRECT",
    "GEOSITE,microsoft," + MICROSOFT,

    // Campus academic databases (default DIRECT for campus IP auth; blocked mirror sites stay proxied).
    "DOMAIN-KEYWORD,sci-hub," + MAIN,
    "DOMAIN-SUFFIX,z-library.sk," + MAIN,
    "DOMAIN-SUFFIX,singlelogin.re," + MAIN,
    "GEOSITE,category-scholar-cn," + SCHOLAR,
    "GEOSITE,category-scholar-!cn," + SCHOLAR,
    "DOMAIN-SUFFIX,webofknowledge.com," + SCHOLAR,
    "DOMAIN-SUFFIX,clarivate.com," + SCHOLAR,
    "DOMAIN-SUFFIX,engineeringvillage.com," + SCHOLAR,
    "DOMAIN-SUFFIX,scopus.com," + SCHOLAR,

    // Overseas payment & general overseas/domestic split
    "GEOSITE,paypal," + MAIN,
    "GEOSITE,geolocation-!cn," + MAIN,
    "GEOSITE,cn,DIRECT",
    "GEOIP,CN,DIRECT",

    // Catch-all
    "MATCH," + FINAL
  ];

  return config;
}
