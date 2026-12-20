<#
.SYNOPSIS
    SilverUID 白银之城破幕（抽卡）记录一键抓取与自动上传脚本（纯 PowerShell + .NET，零外部依赖）
.DESCRIPTION
    1. 启动本机临时代理（仅解密官方抽卡记录域名，其他流量原样直连透传）。
    2. 玩家在游戏内打开破幕记录并在各卡池间切换后，自动捕获各池访问令牌并分页拉取全部历史记录。
    3. 退出前自动还原系统代理并卸载临时证书（try/finally 保障不留残留）。
    4. 若配置了上传地址，自动上传到 SilverUID 服务端导入；否则保存 JSON 到桌面。
#>

if ($PSVersionTable.PSVersion.Major -lt 5) {
    Write-Host "[错误] 需要 Windows PowerShell 5.1 或更高版本。" -ForegroundColor Red
    return
}

$ErrorActionPreference = "Stop"
try { [Console]::OutputEncoding = [System.Text.Encoding]::UTF8 } catch {}
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12

$InjectedUploadUrl = '__SILVER_UPLOAD_URL__'
$InjectedExpectedUid = '__SILVER_EXPECTED_UID__'

$UploadUrl = if ($InjectedUploadUrl -and -not $InjectedUploadUrl.StartsWith('__SILVER_')) { $InjectedUploadUrl } else { $env:SILVER_UPLOAD_URL }
$ExpectedUid = if ($InjectedExpectedUid -and -not $InjectedExpectedUid.StartsWith('__SILVER_')) { $InjectedExpectedUid } else { $env:SILVER_EXPECTED_UID }

Write-Host ""
Write-Host "============================================================" -ForegroundColor Cyan
Write-Host "   SilverUID 《白银之城》抽卡记录一键抓取与上传工具" -ForegroundColor Cyan
Write-Host "============================================================" -ForegroundColor Cyan
if ($ExpectedUid) {
    Write-Host ("  目标绑定 UID : " + $ExpectedUid) -ForegroundColor Yellow
}
if ($UploadUrl) {
    Write-Host "  上传模式     : 抓取完成后自动上传到 Bot 服务端" -ForegroundColor Green
} else {
    Write-Host "  上传模式     : 离线导出（保存 JSON 到桌面，再发给 Bot）" -ForegroundColor Yellow
}
Write-Host ""

$CSharpCode = @'
using System;
using System.Collections.Concurrent;
using System.Collections.Generic;
using System.IO;
using System.IO.Compression;
using System.Net;
using System.Net.Security;
using System.Net.Sockets;
using System.Runtime.InteropServices;
using System.Security.Authentication;
using System.Security.Cryptography;
using System.Security.Cryptography.X509Certificates;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Threading.Tasks;

namespace SilverUidGacha
{
    public class CapturedPool
    {
        public string Key { get; set; }
        public string Host { get; set; }
        public string PoolId { get; set; }
        public string RoleId { get; set; }
        public string Region { get; set; }
        public string WorldId { get; set; }
        public string Lang { get; set; }
        public string ListUrl { get; set; }
        public string Token { get; set; }
        public DateTime CapturedAt { get; set; }
    }

    public static class WinInetHelper
    {
        [DllImport("wininet.dll", SetLastError = true)]
        private static extern bool InternetSetOption(IntPtr hInternet, int dwOption, IntPtr lpBuffer, int dwBufferLength);

        public static void RefreshProxy()
        {
            InternetSetOption(IntPtr.Zero, 39, IntPtr.Zero, 0);
            InternetSetOption(IntPtr.Zero, 37, IntPtr.Zero, 0);
        }
    }

    public static class CertHelper
    {
        public static X509Certificate2 CreateTempCa()
        {
            using (var caKey = new RSACng(2048))
            {
                var req = new CertificateRequest(
                    "CN=SilverUID Gacha Temp CA",
                    caKey,
                    HashAlgorithmName.SHA256,
                    RSASignaturePadding.Pkcs1
                );
                req.CertificateExtensions.Add(new X509BasicConstraintsExtension(true, false, 0, true));
                req.CertificateExtensions.Add(new X509KeyUsageExtension(
                    X509KeyUsageFlags.KeyCertSign | X509KeyUsageFlags.CrlSign | X509KeyUsageFlags.DigitalSignature,
                    true
                ));
                req.CertificateExtensions.Add(new X509SubjectKeyIdentifierExtension(req.PublicKey, false));

                var now = DateTimeOffset.UtcNow;
                using (var raw = req.CreateSelfSigned(now.AddDays(-1), now.AddDays(3)))
                {
                    var pfx = raw.Export(X509ContentType.Pfx, "");
                    return new X509Certificate2(
                        pfx,
                        "",
                        X509KeyStorageFlags.Exportable | X509KeyStorageFlags.UserKeySet
                    );
                }
            }
        }

        public static X509Certificate2 CreateLeafCert(X509Certificate2 caCert, string[] dnsNames)
        {
            using (var leafKey = new RSACng(2048))
            {
                var req = new CertificateRequest(
                    "CN=" + dnsNames[0],
                    leafKey,
                    HashAlgorithmName.SHA256,
                    RSASignaturePadding.Pkcs1
                );
                req.CertificateExtensions.Add(new X509BasicConstraintsExtension(false, false, 0, false));
                req.CertificateExtensions.Add(new X509KeyUsageExtension(
                    X509KeyUsageFlags.DigitalSignature | X509KeyUsageFlags.KeyEncipherment,
                    true
                ));
                var eku = new OidCollection();
                eku.Add(new Oid("1.3.6.1.5.5.7.3.1")); // Server Authentication
                req.CertificateExtensions.Add(new X509EnhancedKeyUsageExtension(eku, false));

                var san = new SubjectAlternativeNameBuilder();
                foreach (var name in dnsNames)
                {
                    san.AddDnsName(name);
                }
                req.CertificateExtensions.Add(san.Build());

                var serial = new byte[12];
                using (var rng = RandomNumberGenerator.Create())
                {
                    rng.GetBytes(serial);
                }
                serial[0] &= 0x7F;

                var now = DateTimeOffset.UtcNow;
                using (var signed = req.Create(caCert, now.AddHours(-2), now.AddDays(2), serial))
                using (var withKey = signed.CopyWithPrivateKey(leafKey))
                {
                    var pfx = withKey.Export(X509ContentType.Pfx, "");
                    return new X509Certificate2(
                        pfx,
                        "",
                        X509KeyStorageFlags.Exportable | X509KeyStorageFlags.UserKeySet
                    );
                }
            }
        }

        public static void InstallToUserRoot(X509Certificate2 caCert)
        {
            var publicOnly = new X509Certificate2(caCert.Export(X509ContentType.Cert));
            using (var store = new X509Store(StoreName.Root, StoreLocation.CurrentUser))
            {
                store.Open(OpenFlags.ReadWrite);
                store.Add(publicOnly);
                store.Close();
            }
        }

        public static void RemoveFromUserRoot(string thumbprint)
        {
            if (string.IsNullOrEmpty(thumbprint)) return;
            using (var store = new X509Store(StoreName.Root, StoreLocation.CurrentUser))
            {
                store.Open(OpenFlags.ReadWrite);
                var found = store.Certificates.Find(X509FindType.FindByThumbprint, thumbprint, false);
                foreach (var cert in found)
                {
                    store.Remove(cert);
                }
                store.Close();
            }
        }
    }

    public class MitmProxy : IDisposable
    {
        private static readonly HashSet<string> TargetHosts = new HashSet<string>(StringComparer.OrdinalIgnoreCase)
        {
            "pd-release-cn-gacha.happyelement.com.cn",
            "pd-release-asia-gacha.silverpalacegame.com"
        };

        private static readonly Regex TokenRe = new Regex(@"window\.GACHA_ACCESS_TOKEN\s*=\s*[""']([^""']+)[""']", RegexOptions.Compiled);
        private static readonly Regex ListUrlRe = new Regex(@"window\.GACHA_LIST_URL\s*=\s*[""']([^""']+)[""']", RegexOptions.Compiled);

        private readonly TcpListener _listener;
        private readonly X509Certificate2 _leafCert;
        private readonly CancellationTokenSource _cts = new CancellationTokenSource();
        private readonly object _redirectLock = new object();
        private Dictionary<string, string> _recentRedirect = null;
        private DateTime _recentRedirectAt = DateTime.MinValue;

        public ConcurrentDictionary<string, CapturedPool> Captures { get; private set; }
        public int Port { get; private set; }

        public MitmProxy(X509Certificate2 leafCert)
        {
            _leafCert = leafCert;
            Captures = new ConcurrentDictionary<string, CapturedPool>(StringComparer.OrdinalIgnoreCase);
            _listener = new TcpListener(IPAddress.Loopback, 0);
            _listener.Start();
            Port = ((IPEndPoint)_listener.LocalEndpoint).Port;
        }

        public void Start()
        {
            Task.Run(async () =>
            {
                while (!_cts.IsCancellationRequested)
                {
                    TcpClient client = null;
                    try
                    {
                        client = await _listener.AcceptTcpClientAsync();
                    }
                    catch
                    {
                        break;
                    }
                    var c = client;
                    var task = Task.Run(() => HandleClientAsync(c));
                    if (task == null) continue;
                }
            });
        }

        public void Stop()
        {
            try { _cts.Cancel(); } catch { }
            try { _listener.Stop(); } catch { }
        }

        public void Dispose()
        {
            Stop();
        }

        private async Task HandleClientAsync(TcpClient client)
        {
            using (client)
            {
                client.ReceiveTimeout = 30000;
                client.SendTimeout = 30000;
                NetworkStream stream = client.GetStream();
                try
                {
                    byte[] headBytes = ReadUntil(stream, "\r\n\r\n", 65536);
                    if (headBytes == null || headBytes.Length == 0) return;

                    string headText = Encoding.ASCII.GetString(headBytes);
                    int firstLineEnd = headText.IndexOf("\r\n", StringComparison.Ordinal);
                    if (firstLineEnd <= 0) return;
                    string firstLine = headText.Substring(0, firstLineEnd);
                    string[] parts = firstLine.Split(' ');
                    if (parts.Length < 2) return;

                    string method = parts[0].ToUpperInvariant();
                    string target = parts[1];

                    if (method == "CONNECT")
                    {
                        string host = target;
                        int port = 443;
                        int colon = target.LastIndexOf(':');
                        if (colon > 0)
                        {
                            host = target.Substring(0, colon);
                            int parsed;
                            if (int.TryParse(target.Substring(colon + 1), out parsed)) port = parsed;
                        }

                        byte[] okResp = Encoding.ASCII.GetBytes("HTTP/1.1 200 Connection Established\r\n\r\n");
                        await stream.WriteAsync(okResp, 0, okResp.Length);
                        await stream.FlushAsync();

                        if (TargetHosts.Contains(host))
                        {
                            await HandleMitmTlsAsync(stream, host, port);
                        }
                        else
                        {
                            await TunnelRawAsync(stream, host, port);
                        }
                    }
                    else
                    {
                        // 非 CONNECT 普通 HTTP 请求，直接返回 502（游戏抽卡页全走 HTTPS）
                        byte[] resp = Encoding.ASCII.GetBytes("HTTP/1.1 502 Bad Gateway\r\nContent-Length: 0\r\nConnection: close\r\n\r\n");
                        await stream.WriteAsync(resp, 0, resp.Length);
                    }
                }
                catch
                {
                    // 忽略单次断开连接
                }
            }
        }

        private static async Task TunnelRawAsync(Stream clientStream, string host, int port)
        {
            using (var upstream = new TcpClient())
            {
                await upstream.ConnectAsync(host, port);
                using (var upStream = upstream.GetStream())
                {
                    var t1 = clientStream.CopyToAsync(upStream);
                    var t2 = upStream.CopyToAsync(clientStream);
                    await Task.WhenAny(t1, t2);
                }
            }
        }

        private async Task HandleMitmTlsAsync(Stream clientStream, string host, int port)
        {
            using (var clientSsl = new SslStream(clientStream, false))
            {
                await clientSsl.AuthenticateAsServerAsync(_leafCert, false, SslProtocols.Tls12, false);

                byte[] reqHeadBytes = ReadUntil(clientSsl, "\r\n\r\n", 131072);
                if (reqHeadBytes == null || reqHeadBytes.Length == 0) return;

                string reqHead = Encoding.GetEncoding("ISO-8859-1").GetString(reqHeadBytes);
                string[] lines = reqHead.Split(new[] { "\r\n" }, StringSplitOptions.None);
                if (lines.Length == 0) return;

                string[] reqParts = lines[0].Split(' ');
                if (reqParts.Length < 2) return;
                string method = reqParts[0];
                string path = reqParts[1];

                var reqHeaders = new List<KeyValuePair<string, string>>();
                int reqContentLength = 0;
                for (int i = 1; i < lines.Length; i++)
                {
                    if (string.IsNullOrEmpty(lines[i])) break;
                    int idx = lines[i].IndexOf(':');
                    if (idx <= 0) continue;
                    string k = lines[i].Substring(0, idx).Trim();
                    string v = lines[i].Substring(idx + 1).Trim();
                    reqHeaders.Add(new KeyValuePair<string, string>(k, v));
                    if (k.Equals("Content-Length", StringComparison.OrdinalIgnoreCase))
                    {
                        int.TryParse(v, out reqContentLength);
                    }
                }

                byte[] reqBody = reqContentLength > 0 ? ReadExact(clientSsl, reqContentLength) : new byte[0];

                // 请求上游
                using (var upTcp = new TcpClient())
                {
                    await upTcp.ConnectAsync(host, port);
                    using (var upSsl = new SslStream(upTcp.GetStream(), false))
                    {
                        await upSsl.AuthenticateAsClientAsync(host);

                        var sb = new StringBuilder();
                        sb.Append(method).Append(" ").Append(path).Append(" HTTP/1.1\r\n");
                        bool hasHost = false;
                        foreach (var kv in reqHeaders)
                        {
                            string lk = kv.Key.ToLowerInvariant();
                            if (lk == "proxy-connection" || lk == "connection" || lk == "accept-encoding" || lk == "content-length" || lk == "transfer-encoding")
                                continue;
                            if (lk == "host") hasHost = true;
                            sb.Append(kv.Key).Append(": ").Append(kv.Value).Append("\r\n");
                        }
                        if (!hasHost) sb.Append("Host: ").Append(host).Append("\r\n");
                        sb.Append("Accept-Encoding: identity\r\n");
                        sb.Append("Connection: close\r\n");
                        if (reqBody.Length > 0) sb.Append("Content-Length: ").Append(reqBody.Length).Append("\r\n");
                        sb.Append("\r\n");

                        byte[] outHead = Encoding.GetEncoding("ISO-8859-1").GetBytes(sb.ToString());
                        await upSsl.WriteAsync(outHead, 0, outHead.Length);
                        if (reqBody.Length > 0) await upSsl.WriteAsync(reqBody, 0, reqBody.Length);
                        await upSsl.FlushAsync();

                        // 读取上游响应
                        byte[] respHeadBytes = ReadUntil(upSsl, "\r\n\r\n", 131072);
                        if (respHeadBytes == null || respHeadBytes.Length == 0) return;

                        string respHead = Encoding.GetEncoding("ISO-8859-1").GetString(respHeadBytes);
                        string[] rLines = respHead.Split(new[] { "\r\n" }, StringSplitOptions.None);
                        string statusLine = rLines[0];

                        var respHeaders = new List<KeyValuePair<string, string>>();
                        bool isChunked = false;
                        int respContentLength = -1;
                        string contentEncoding = "";

                        for (int i = 1; i < rLines.Length; i++)
                        {
                            if (string.IsNullOrEmpty(rLines[i])) break;
                            int idx = rLines[i].IndexOf(':');
                            if (idx <= 0) continue;
                            string k = rLines[i].Substring(0, idx).Trim();
                            string v = rLines[i].Substring(idx + 1).Trim();
                            respHeaders.Add(new KeyValuePair<string, string>(k, v));
                            if (k.Equals("Transfer-Encoding", StringComparison.OrdinalIgnoreCase) && v.IndexOf("chunked", StringComparison.OrdinalIgnoreCase) >= 0)
                                isChunked = true;
                            else if (k.Equals("Content-Length", StringComparison.OrdinalIgnoreCase))
                                int.TryParse(v, out respContentLength);
                            else if (k.Equals("Content-Encoding", StringComparison.OrdinalIgnoreCase))
                                contentEncoding = v;
                        }

                        byte[] respBody;
                        if (isChunked) respBody = ReadChunked(upSsl);
                        else if (respContentLength >= 0) respBody = ReadExact(upSsl, respContentLength);
                        else respBody = ReadToEnd(upSsl);

                        InspectResponse(host, path, contentEncoding, respBody);

                        // 回传给游戏内嵌浏览器
                        var outSb = new StringBuilder();
                        outSb.Append(statusLine).Append("\r\n");
                        foreach (var kv in respHeaders)
                        {
                            string lk = kv.Key.ToLowerInvariant();
                            if (lk == "transfer-encoding" || lk == "content-length" || lk == "connection")
                                continue;
                            outSb.Append(kv.Key).Append(": ").Append(kv.Value).Append("\r\n");
                        }
                        outSb.Append("Content-Length: ").Append(respBody.Length).Append("\r\n");
                        outSb.Append("Connection: close\r\n\r\n");

                        byte[] clientOutHead = Encoding.GetEncoding("ISO-8859-1").GetBytes(outSb.ToString());
                        await clientSsl.WriteAsync(clientOutHead, 0, clientOutHead.Length);
                        if (respBody.Length > 0) await clientSsl.WriteAsync(respBody, 0, respBody.Length);
                        await clientSsl.FlushAsync();
                    }
                }
            }
        }

        private void InspectResponse(string host, string path, string contentEncoding, byte[] body)
        {
            var qs = ParseQuery(path);
            if (path.IndexOf("/gacha/redirect", StringComparison.OrdinalIgnoreCase) >= 0)
            {
                lock (_redirectLock)
                {
                    _recentRedirect = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
                    _recentRedirect["host"] = host;
                    foreach (var kv in qs) _recentRedirect[kv.Key] = kv.Value;
                    _recentRedirectAt = DateTime.UtcNow;
                }
            }

            byte[] plain = body;
            if (!string.IsNullOrEmpty(contentEncoding) && contentEncoding.IndexOf("gzip", StringComparison.OrdinalIgnoreCase) >= 0)
            {
                try
                {
                    using (var ms = new MemoryStream(body))
                    using (var gz = new GZipStream(ms, CompressionMode.Decompress))
                    using (var outMs = new MemoryStream())
                    {
                        gz.CopyTo(outMs);
                        plain = outMs.ToArray();
                    }
                }
                catch { }
            }

            string text = Encoding.UTF8.GetString(plain);
            var tm = TokenRe.Match(text);
            if (!tm.Success) return;

            string token = tm.Groups[1].Value.Trim();
            if (string.IsNullOrEmpty(token)) return;

            var lm = ListUrlRe.Match(text);
            string listUrl = lm.Success ? lm.Groups[1].Value.Trim() : "/server/index.php/gacha/get_list";

            Dictionary<string, string> ctx = null;
            lock (_redirectLock)
            {
                if (_recentRedirect != null && (DateTime.UtcNow - _recentRedirectAt).TotalSeconds < 60)
                {
                    ctx = new Dictionary<string, string>(_recentRedirect, StringComparer.OrdinalIgnoreCase);
                }
            }

            string poolId = GetParam(ctx, qs, "pool_id", "unknown");
            string roleId = GetParam(ctx, qs, "role_id", "");
            string region = GetParam(ctx, qs, "region", host.IndexOf("happyelement", StringComparison.OrdinalIgnoreCase) >= 0 ? "cn" : "asia").ToLowerInvariant();
            string worldId = GetParam(ctx, qs, "world_id", "");
            string lang = GetParam(ctx, qs, "lang", "c_zh");
            string capHost = (ctx != null && ctx.ContainsKey("host")) ? ctx["host"] : host;

            string key = region + ":" + roleId + ":" + poolId;
            Captures[key] = new CapturedPool
            {
                Key = key,
                Host = capHost,
                PoolId = poolId,
                RoleId = roleId,
                Region = region,
                WorldId = worldId,
                Lang = lang,
                ListUrl = listUrl,
                Token = token,
                CapturedAt = DateTime.Now
            };
        }

        private static string GetParam(Dictionary<string, string> ctx, Dictionary<string, string> qs, string name, string fallback)
        {
            string val;
            if (ctx != null && ctx.TryGetValue(name, out val) && !string.IsNullOrEmpty(val)) return val;
            if (qs != null && qs.TryGetValue(name, out val) && !string.IsNullOrEmpty(val)) return val;
            return fallback;
        }

        private static Dictionary<string, string> ParseQuery(string path)
        {
            var dict = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
            int qIdx = path.IndexOf('?');
            if (qIdx < 0 || qIdx + 1 >= path.Length) return dict;
            string query = path.Substring(qIdx + 1);
            foreach (var part in query.Split('&'))
            {
                if (string.IsNullOrEmpty(part)) continue;
                int eq = part.IndexOf('=');
                if (eq > 0)
                {
                    string k = Uri.UnescapeDataString(part.Substring(0, eq).Replace('+', ' '));
                    string v = Uri.UnescapeDataString(part.Substring(eq + 1).Replace('+', ' '));
                    dict[k] = v;
                }
            }
            return dict;
        }

        private static byte[] ReadUntil(Stream stream, string marker, int maxBytes)
        {
            byte[] pat = Encoding.ASCII.GetBytes(marker);
            using (var ms = new MemoryStream())
            {
                int matched = 0;
                while (ms.Length < maxBytes)
                {
                    int b = stream.ReadByte();
                    if (b < 0) return ms.Length > 0 ? ms.ToArray() : null;
                    ms.WriteByte((byte)b);
                    if ((byte)b == pat[matched])
                    {
                        matched++;
                        if (matched == pat.Length) return ms.ToArray();
                    }
                    else
                    {
                        matched = ((byte)b == pat[0]) ? 1 : 0;
                    }
                }
                return ms.ToArray();
            }
        }

        private static byte[] ReadExact(Stream stream, int length)
        {
            byte[] buf = new byte[length];
            int offset = 0;
            while (offset < length)
            {
                int n = stream.Read(buf, offset, length - offset);
                if (n <= 0) break;
                offset += n;
            }
            if (offset == length) return buf;
            byte[] trimmed = new byte[offset];
            Buffer.BlockCopy(buf, 0, trimmed, 0, offset);
            return trimmed;
        }

        private static byte[] ReadChunked(Stream stream)
        {
            using (var ms = new MemoryStream())
            {
                while (true)
                {
                    byte[] lineBytes = ReadUntil(stream, "\r\n", 1024);
                    if (lineBytes == null) break;
                    string line = Encoding.ASCII.GetString(lineBytes).Trim();
                    int semi = line.IndexOf(';');
                    if (semi >= 0) line = line.Substring(0, semi);
                    int chunkSize;
                    if (!int.TryParse(line, System.Globalization.NumberStyles.HexNumber, null, out chunkSize) || chunkSize <= 0)
                    {
                        ReadUntil(stream, "\r\n", 1024);
                        break;
                    }
                    byte[] chunk = ReadExact(stream, chunkSize);
                    ms.Write(chunk, 0, chunk.Length);
                    ReadExact(stream, 2); // trailing CRLF
                }
                return ms.ToArray();
            }
        }

        private static byte[] ReadToEnd(Stream stream)
        {
            using (var ms = new MemoryStream())
            {
                byte[] buf = new byte[8192];
                int n;
                while ((n = stream.Read(buf, 0, buf.Length)) > 0)
                {
                    ms.Write(buf, 0, n);
                }
                return ms.ToArray();
            }
        }
    }
}
'@

if (-not ("SilverUidGacha.MitmProxy" -as [type])) {
    if ($PSVersionTable.PSEdition -eq "Core") {
        Add-Type -TypeDefinition $CSharpCode -Language CSharp -IgnoreWarnings
    } else {
        Add-Type -TypeDefinition $CSharpCode -Language CSharp -ReferencedAssemblies @("System.dll", "System.Core.dll") -IgnoreWarnings
    }
}

$InetRegPath = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Internet Settings"

function Get-ProxyBackup {
    $props = Get-ItemProperty -Path $InetRegPath
    return @{
        ProxyEnable   = if ($null -ne $props.ProxyEnable) { $props.ProxyEnable } else { $null }
        ProxyServer   = if ($null -ne $props.ProxyServer) { $props.ProxyServer } else { $null }
        ProxyOverride = if ($null -ne $props.ProxyOverride) { $props.ProxyOverride } else { $null }
    }
}

function Set-LocalProxy([int]$Port) {
    Set-ItemProperty -Path $InetRegPath -Name "ProxyEnable" -Value 1 -Type DWord
    Set-ItemProperty -Path $InetRegPath -Name "ProxyServer" -Value ("127.0.0.1:" + $Port) -Type String
    Set-ItemProperty -Path $InetRegPath -Name "ProxyOverride" -Value "localhost;127.*" -Type String
    [SilverUidGacha.WinInetHelper]::RefreshProxy()
}

function Restore-Proxy($Backup) {
    if ($null -eq $Backup) { return }
    foreach ($name in @("ProxyEnable", "ProxyServer", "ProxyOverride")) {
        $val = $Backup[$name]
        if ($null -ne $val) {
            $type = if ($name -eq "ProxyEnable") { "DWord" } else { "String" }
            Set-ItemProperty -Path $InetRegPath -Name $name -Value $val -Type $type -ErrorAction SilentlyContinue
        } else {
            Remove-ItemProperty -Path $InetRegPath -Name $name -ErrorAction SilentlyContinue
        }
    }
    [SilverUidGacha.WinInetHelper]::RefreshProxy()
}

function Get-PoolDisplayName([string]$PoolId) {
    switch ($PoolId) {
        "1001" { return "固定剧目" }
        "2001" { return "限时剧目" }
        "3001" { return "限时独白" }
        "1002" { return "新手/特殊卡池" }
        default { return ("卡池 " + $PoolId) }
    }
}

function Invoke-DirectGachaGet([string]$Url, [string]$Token, [string]$HostName) {
    $req = [System.Net.HttpWebRequest]::Create($Url)
    $req.Method = "GET"
    $req.Proxy = $null
    $req.Timeout = 20000
    $req.ReadWriteTimeout = 20000
    $req.UserAgent = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36"
    $req.Accept = "application/json, text/plain, */*"
    $req.Referer = ("https://" + $HostName + "/")
    $req.Headers.Add("Authorization", ("Bearer " + $Token))
    $resp = $req.GetResponse()
    try {
        $sr = New-Object System.IO.StreamReader($resp.GetResponseStream(), [System.Text.Encoding]::UTF8)
        return $sr.ReadToEnd()
    } finally {
        $resp.Close()
    }
}

function Fetch-PoolRecords($Cap) {
    $allRows = New-Object System.Collections.Generic.List[object]
    $base = if ($Cap.ListUrl -match "^https?://") { $Cap.ListUrl } else { "https://" + $Cap.Host + $Cap.ListUrl }
    $page = 1
    $cursor = ""
    $totalPages = $null
    $intervalMs = 1100
    Start-Sleep -Milliseconds 1200

    while ($page -le 500) {
        $ts = [DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds()
        $sep = if ($base.Contains("?")) { "&" } else { "?" }
        $url = "{0}{1}page={2}&cursor={3}&t={4}" -f $base, $sep, $page, [Uri]::EscapeDataString($cursor), $ts

        $payload = $null
        for ($attempt = 1; $attempt -le 6; $attempt++) {
            try {
                $raw = Invoke-DirectGachaGet -Url $url -Token $Cap.Token -HostName $Cap.Host
                $parsed = $raw | ConvertFrom-Json
                if ($parsed.code -eq 0 -and $null -ne $parsed.data) {
                    $payload = $parsed
                    break
                }
                $desc = [string]($parsed.desc)
                if ($desc -match "busy|limit|too many|rate|频繁") {
                    Start-Sleep -Seconds ([Math]::Min(10, 2 * $attempt))
                    continue
                }
                Write-Host ("  [警告] 卡池 {0} 第 {1} 页接口返回 code={2} {3}" -f $Cap.PoolId, $page, $parsed.code, $desc) -ForegroundColor Yellow
                return $allRows
            } catch [System.Net.WebException] {
                $httpResp = $_.Exception.Response -as [System.Net.HttpWebResponse]
                if ($null -ne $httpResp -and [int]$httpResp.StatusCode -eq 429) {
                    $waitSec = [Math]::Min(15, 2 * $attempt)
                    Write-Host ("  [限流] 卡池 {0} 第 {1} 页触发 HTTP 429，等待 {2}s 重试..." -f $Cap.PoolId, $page, $waitSec) -ForegroundColor DarkYellow
                    Start-Sleep -Seconds $waitSec
                    $intervalMs = [Math]::Min(2200, [int]($intervalMs * 1.35))
                    continue
                }
                if ($null -ne $httpResp -and ([int]$httpResp.StatusCode -ge 500)) {
                    Start-Sleep -Seconds (2 * $attempt)
                    continue
                }
                Write-Host ("  [警告] 卡池 {0} 第 {1} 页请求失败: {2}" -f $Cap.PoolId, $page, $_.Exception.Message) -ForegroundColor Yellow
                return $allRows
            } catch {
                Start-Sleep -Seconds (2 * $attempt)
            }
        }

        if ($null -eq $payload) {
            Write-Host ("  [警告] 卡池 {0} 第 {1} 页多次重试失败，提前结束该池拉取" -f $Cap.PoolId, $page) -ForegroundColor Yellow
            break
        }

        $data = $payload.data
        $rows = $data.log_data
        if ($null -ne $rows) {
            foreach ($r in $rows) {
                $allRows.Add([ordered]@{
                    pool_type_name = [string]$r.pool_type_name
                    item_name      = [string]$r.item_name
                    item_type_name = [string]$r.item_type_name
                    date           = [string]$r.date
                    level          = [int]$r.level
                })
            }
        }
        if ($page -eq 1 -and $null -ne $data.total_page) {
            $totalPages = [Math]::Max(1, [int]$data.total_page)
        }
        $tpDisplay = if ($null -ne $totalPages) { $totalPages } else { "?" }
        Write-Host ("  [{0}] 第 {1}/{2} 页，累计 {3} 条" -f (Get-PoolDisplayName $Cap.PoolId), $page, $tpDisplay, $allRows.Count)

        $nxt = [string]($data.next_cursor)
        if ([string]::IsNullOrEmpty($nxt) -or $nxt -eq $cursor) {
            break
        }
        $cursor = $nxt
        $page++
        if ($null -ne $totalPages -and $page -gt $totalPages) {
            break
        }
        Start-Sleep -Milliseconds $intervalMs
    }

    return $allRows
}

$proxyBackup = $null
$caCert = $null
$caThumbprint = ""
$proxy = $null
$capturedList = @()

try {
    Write-Host "[1/4] 正在生成临时自签证书（仅用于本机抓包，退出时自动清理）..." -ForegroundColor Cyan
    Write-Host "      如 Windows 弹出证书信任确认框，请点击「是(Y)」继续。" -ForegroundColor Gray
    $caCert = [SilverUidGacha.CertHelper]::CreateTempCa()
    $caThumbprint = $caCert.Thumbprint
    [SilverUidGacha.CertHelper]::InstallToUserRoot($caCert)

    $leafCert = [SilverUidGacha.CertHelper]::CreateLeafCert(
        $caCert,
        @("pd-release-cn-gacha.happyelement.com.cn", "pd-release-asia-gacha.silverpalacegame.com")
    )

    $proxyBackup = Get-ProxyBackup
    $proxy = New-Object SilverUidGacha.MitmProxy($leafCert)
    $proxy.Start()
    Set-LocalProxy -Port $proxy.Port

    Write-Host ("[2/4] 本机临时代理已启动: 127.0.0.1:" + $proxy.Port) -ForegroundColor Green
    Write-Host ""
    Write-Host ">>> 请在《白银之城》游戏内操作：" -ForegroundColor Yellow
    Write-Host "    1. 打开【破幕（抽卡）】页面，点击【查看记录】。" -ForegroundColor White
    Write-Host "    2. 依次切换你想同步的每个卡池（如 限时剧目 / 限时独白 / 固定剧目），每个池等记录加载出来。" -ForegroundColor White
    Write-Host "    3. 下方会实时显示已捕获的卡池；全部切换完后，回到本窗口按【回车 Enter】开始拉取。" -ForegroundColor White
    Write-Host ""

    $printed = @{}
    while ($true) {
        foreach ($kv in $proxy.Captures.GetEnumerator()) {
            $cap = $kv.Value
            if (-not $printed.ContainsKey($cap.Key) -or $printed[$cap.Key] -ne $cap.Token) {
                $printed[$cap.Key] = $cap.Token
                $srv = if ($cap.Region -eq "cn") { "国服" } else { "国际服" }
                $uidTag = if ($cap.RoleId) { $cap.RoleId } else { "未知" }
                Write-Host ("  [已捕获] [{0}] UID={1} | {2} (pool_id={3})" -f $srv, $uidTag, (Get-PoolDisplayName $cap.PoolId), $cap.PoolId) -ForegroundColor Green
                if ($ExpectedUid -and $cap.RoleId -and ($cap.RoleId -ne $ExpectedUid)) {
                    Write-Host ("  [注意] 当前捕获 UID({0}) 与 Bot 绑定 UID({1}) 不一致！上传时仅会提交匹配 UID 的记录。" -f $cap.RoleId, $ExpectedUid) -ForegroundColor Red
                }
            }
        }
        if ([Console]::KeyAvailable) {
            $key = [Console]::ReadKey($true)
            if ($key.Key -eq [ConsoleKey]::Enter) {
                break
            }
        }
        Start-Sleep -Milliseconds 300
    }

    $capturedList = @($proxy.Captures.Values)
} finally {
    if ($null -ne $proxy) {
        try { $proxy.Stop() } catch {}
    }
    if ($null -ne $proxyBackup) {
        Restore-Proxy $proxyBackup
        Write-Host ""
        Write-Host "[清理] 系统代理已还原。" -ForegroundColor DarkGray
    }
    if ($caThumbprint) {
        try {
            [SilverUidGacha.CertHelper]::RemoveFromUserRoot($caThumbprint)
            Write-Host "[清理] 临时自签证书已从当前用户受信任根证书中移除。" -ForegroundColor DarkGray
        } catch {
            Write-Host "[提示] 临时证书卸载遇到异常，可在 certmgr.msc -> 受信任的根证书颁发机构 手动移除 SilverUID Gacha Temp CA。" -ForegroundColor Yellow
        }
    }
    $env:SILVER_UPLOAD_URL = $null
    $env:SILVER_EXPECTED_UID = $null
}

if ($capturedList.Count -eq 0) {
    Write-Host ""
    Write-Host "[结束] 未捕获到任何卡池凭证。请确认游戏内确实打开了抽卡记录页面后重试。" -ForegroundColor Yellow
    return
}

# 按 (role_id, region) 分组，支持玩家一次只上传目标 UID
$grouped = @{}
foreach ($cap in $capturedList) {
    $rid = if ($cap.RoleId) { $cap.RoleId } else { "unknown" }
    $gkey = $rid + "|" + $cap.Region
    if (-not $grouped.ContainsKey($gkey)) {
        $grouped[$gkey] = New-Object System.Collections.Generic.List[object]
    }
    $grouped[$gkey].Add($cap)
}

# 如果指定了 ExpectedUid 且匹配到了该 UID，优先只拉取目标 UID
$targetGroups = @()
if ($ExpectedUid) {
    foreach ($gkey in $grouped.Keys) {
        if ($gkey.StartsWith($ExpectedUid + "|")) {
            $targetGroups += $gkey
        }
    }
}
if ($targetGroups.Count -eq 0) {
    $targetGroups = @($grouped.Keys)
}

Write-Host ""
Write-Host "[3/4] 开始分页拉取抽卡历史记录（已开启防限流节流，请耐心等待）..." -ForegroundColor Cyan

$desktop = [Environment]::GetFolderPath("Desktop")
if (-not $desktop) { $desktop = (Get-Location).Path }

foreach ($gkey in $targetGroups) {
    $caps = $grouped[$gkey]
    $roleId = $caps[0].RoleId
    $region = $caps[0].Region
    $poolsObj = [ordered]@{}
    $totalCount = 0

    Write-Host ""
    Write-Host ("--- 正在拉取 UID={0} ({1})，共 {2} 个卡池 ---" -f $roleId, $region, $caps.Count) -ForegroundColor Cyan

    foreach ($cap in ($caps | Sort-Object PoolId)) {
        $rows = Fetch-PoolRecords $cap
        $poolsObj[[string]$cap.PoolId] = @($rows)
        $totalCount += $rows.Count
    }

    $exportPayload = [ordered]@{
        schema      = "silveruid_gacha_v1"
        role_id     = [string]$roleId
        region      = [string]$region
        exported_at = (Get-Date).ToString("yyyy-MM-ddTHH:mm:ssK")
        pools       = $poolsObj
    }

    $jsonText = $exportPayload | ConvertTo-Json -Depth 10 -Compress
    $jsonBytes = [System.Text.Encoding]::UTF8.GetBytes($jsonText)

    Write-Host ""
    Write-Host ("[4/4] UID={0} 拉取完成，共计 {1} 条抽卡记录。" -f $roleId, $totalCount) -ForegroundColor Green

    $uploaded = $false
    if ($UploadUrl -and (-not $ExpectedUid -or $roleId -eq $ExpectedUid)) {
        Write-Host "      正在自动上传至 SilverUID 服务端..." -ForegroundColor Cyan
        try {
            $resp = Invoke-RestMethod `
                -Uri $UploadUrl `
                -Method Post `
                -Body $jsonBytes `
                -ContentType "application/json; charset=utf-8" `
                -TimeoutSec 30
            if ($resp -and $resp.ok) {
                $uploaded = $true
                Write-Host ("  [上传成功] " + $resp.message) -ForegroundColor Green
                Write-Host "  你现在可以直接在聊天窗口查看 Bot 推送的抽卡记录，或发送「by抽卡记录」查看。" -ForegroundColor Green
            } else {
                $errMsg = if ($resp -and $resp.message) { $resp.message } else { "服务端返回异常" }
                Write-Host ("  [上传被拒绝] " + $errMsg) -ForegroundColor Red
            }
        } catch {
            $errDetail = $_.Exception.Message
            try {
                $webResp = $_.Exception.Response
                if ($null -ne $webResp) {
                    $sr = New-Object System.IO.StreamReader($webResp.GetResponseStream(), [System.Text.Encoding]::UTF8)
                    $bodyText = $sr.ReadToEnd()
                    if ($bodyText) {
                        $errJson = $bodyText | ConvertFrom-Json
                        if ($errJson -and $errJson.message) { $errDetail = $errJson.message }
                    }
                }
            } catch {}
            Write-Host ("  [上传失败] " + $errDetail) -ForegroundColor Red
        }
    }

    if (-not $uploaded) {
        $safeUid = if ($roleId) { $roleId } else { "unknown" }
        $outFile = Join-Path $desktop ("silver_gacha_" + $safeUid + ".json")
        [System.IO.File]::WriteAllBytes($outFile, $jsonBytes)
        Write-Host ("  [已保存本地文件] " + $outFile) -ForegroundColor Yellow
        Write-Host "  请将该 JSON 文件发送给 Bot（私聊或群聊均可）即可完成导入！" -ForegroundColor Yellow
    }
}

Write-Host ""
Write-Host "全部流程已结束。" -ForegroundColor Cyan
