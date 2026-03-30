package com.aiops.admin.wan;

import lombok.RequiredArgsConstructor;
import org.springframework.stereotype.Service;

import java.time.Duration;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/**
 * Public-WAN ops facade: SSH from admin JVM + optional Playwright screenshot (credentials never persisted).
 */
@Service
@RequiredArgsConstructor
public class WanOpsService {

    private final WanSshService wanSshService;
    private final WanPlaywrightService wanPlaywrightService;

    public Map<String, Object> ssh(
            String host,
            int port,
            String username,
            char[] password,
            String command
    ) throws Exception {
        WanSshResult r = wanSshService.execute(host, port, username, password, command, Duration.ofSeconds(90));
        LinkedHashMap<String, Object> m = new LinkedHashMap<>();
        m.put("ok", r.ok());
        m.put("exitStatus", r.exitStatus());
        m.put("stdout", r.stdout());
        m.put("stderr", r.stderr());
        return m;
    }

    public Map<String, Object> webVerify(String url, int timeoutMs) {
        LinkedHashMap<String, Object> m = new LinkedHashMap<>();
        String b64 = wanPlaywrightService.screenshotPngBase64(url, timeoutMs);
        m.put("ok", true);
        m.put("mime", "image/png");
        m.put("base64", b64);
        return m;
    }

    public Map<String, Object> pipeline(
            String host,
            int port,
            String username,
            char[] password,
            String sshCommand,
            String verifyUrl,
            int verifyTimeoutMs
    ) throws Exception {
        LinkedHashMap<String, Object> out = new LinkedHashMap<>();
        Map<String, Object> sshPart = ssh(host, port, username, password, sshCommand);
        out.put("ssh", sshPart);
        int exit = ((Number) sshPart.get("exitStatus")).intValue();
        boolean sshCmdOk = exit == 0;
        boolean wantVerify = verifyUrl != null && !verifyUrl.isBlank();
        boolean verifyOk = !wantVerify;
        if (wantVerify) {
            try {
                Map<String, Object> wv = webVerify(verifyUrl, verifyTimeoutMs);
                out.put("webVerify", wv);
                verifyOk = Boolean.TRUE.equals(wv.get("ok"));
            } catch (Exception e) {
                out.put("webVerify", Map.of("ok", false, "message", e.getMessage()));
                verifyOk = false;
            }
        } else {
            out.put("webVerify", Map.of("ok", false, "message", "skipped_no_url"));
        }
        out.put("ok", sshCmdOk && verifyOk);
        return out;
    }

    /** MCP-style tool registry for operator integrations (HTTP + TLS). */
    public List<Map<String, Object>> toolDescriptors() {
        return List.of(
                Map.of(
                        "name", "wan_ssh_execute",
                        "description", "Run a shell command on a public-routable host via SSH from the admin server (no EXE)."
                ),
                Map.of(
                        "name", "wan_web_verify",
                        "description", "Headless Chromium screenshot of an https URL from the admin server."
                ),
                Map.of(
                        "name", "wan_ops_auto_pipeline",
                        "description", "Run wan_ssh_execute then wan_web_verify in one shot (full auto, no EXE)."
                )
        );
    }

    @SuppressWarnings("unchecked")
    public Map<String, Object> invokeTool(String tool, Map<String, Object> arguments) throws Exception {
        if (tool == null || tool.isBlank()) {
            return Map.of("ok", false, "message", "missing_tool");
        }
        Map<String, Object> args = arguments != null ? arguments : Map.of();
        return switch (tool) {
            case "wan_ssh_execute" -> ssh(
                    str(args.get("host")),
                    intArg(args.get("port"), 22),
                    str(args.get("username")),
                    WanSecretUtil.toChars(str(args.get("password"))),
                    firstStr(args, "command")
            );
            case "wan_web_verify" -> webVerify(firstStr(args, "url"), intArg(args.get("timeout_ms"), 30_000));
            case "wan_ops_auto_pipeline" -> pipeline(
                    firstStr(args, "host"),
                    intArg(args.get("port"), 22),
                    firstStr(args, "username"),
                    WanSecretUtil.toChars(firstStr(args, "password")),
                    firstStr(args, "ssh_command", "sshCommand"),
                    firstStr(args, "verify_url", "verifyUrl"),
                    intArg(args.get("verify_timeout_ms"), 30_000)
            );
            default -> Map.of("ok", false, "message", "unknown_tool:" + tool);
        };
    }

    private static String str(Object o) {
        return o == null ? "" : String.valueOf(o).trim();
    }

    private static String firstStr(java.util.Map<String, Object> m, String... keys) {
        for (String k : keys) {
            if (m.containsKey(k) && m.get(k) != null) {
                String v = str(m.get(k));
                if (!v.isEmpty()) {
                    return v;
                }
            }
        }
        return "";
    }

    private static int intArg(Object o, int def) {
        if (o instanceof Number n) {
            return n.intValue();
        }
        try {
            return Integer.parseInt(str(o));
        } catch (Exception e) {
            return def;
        }
    }
}
