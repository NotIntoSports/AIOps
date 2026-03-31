package com.aiops.admin.service;

import com.aiops.admin.config.AiOpsProperties;
import com.aiops.admin.dto.AnalyzeLogsRequest;
import com.aiops.admin.dto.UsageDto;
import com.aiops.admin.entity.AdminErrorLog;
import com.aiops.admin.entity.AuthCode;
import com.aiops.admin.repo.AdminErrorLogRepository;
import com.aiops.admin.repo.AuthCodeRepository;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.node.ArrayNode;
import com.fasterxml.jackson.databind.node.ObjectNode;
import lombok.RequiredArgsConstructor;
import org.springframework.data.domain.PageRequest;
import org.springframework.stereotype.Service;

import java.time.Instant;
import java.time.ZoneId;
import java.time.format.DateTimeFormatter;
import java.util.Comparator;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Optional;

@Service
@RequiredArgsConstructor
public class ManageLogAnalysisService {

    private static final int MAX_IDS = 40;
    private static final int MAX_ROWS_PAGE = 50;
    private static final int MAX_DETAIL_CHARS = 2_000;
    private static final DateTimeFormatter FMT =
            DateTimeFormatter.ofPattern("yyyy-MM-dd HH:mm:ss").withZone(ZoneId.systemDefault());

    private static final String LOG_ANALYSIS_SYSTEM =
            "你是企业 AIOps 管理台的日志分析助手。用户粘贴的是服务端「运行日志」摘录（含中继成功 INFO、失败 ERROR/WARN 等）。"
                    + "请用中文简洁输出：总体态势、异常模式、可疑根因、对管理员的可执行排查步骤；不要编造日志中不存在的事实。"
                    + "若信息不足，说明还缺少哪些数据。";

    private final MultiProviderRelayService multiProviderRelayService;
    private final AdminErrorLogRepository adminErrorLogRepository;
    private final AdminErrorLogService adminErrorLogService;
    private final AuthCodeRepository authCodeRepository;
    private final AuthCodeService authCodeService;
    private final AiOpsProperties aiOpsProperties;
    private final ObjectMapper mapper = new ObjectMapper();

    public Map<String, Object> analyze(AnalyzeLogsRequest req) {
        String licenseCfg = aiOpsProperties.getManage().getLogAnalysisLicenseId();
        if (licenseCfg == null || licenseCfg.isBlank()) {
            return err("log_analysis_license_not_configured", null);
        }
        String billTo = licenseCfg.trim();

        Optional<String> licErr = validateBillingLicense(billTo);
        if (licErr.isPresent()) {
            return err(licErr.get(), null);
        }

        List<AdminErrorLog> entries = resolveEntries(req);
        if (entries.isEmpty()) {
            return err("log_analysis_no_logs", null);
        }

        String userContent = buildUserPayload(entries, req.getQuestion());
        ArrayNode messages = mapper.createArrayNode();
        ObjectNode user = messages.addObject();
        user.put("role", "user");
        user.put("content", userContent);

        MultiProviderRelayService.RelayResult relay =
                multiProviderRelayService.chatCompletionsPlain(messages, null, null, LOG_ANALYSIS_SYSTEM);
        if (!relay.ok()) {
            return err("log_analysis_upstream", relay.errorMessage());
        }

        UsageDto usage = relay.usage() != null
                ? relay.usage()
                : UsageDto.builder().promptTokens(0).completionTokens(0).totalTokens(0).build();
        int total = Math.max(usage.getTotalTokens(), usage.getPromptTokens() + usage.getCompletionTokens());
        if (total > 0) {
            authCodeService.recordUsage(billTo, total, relay.providerName(), relay.providerModel());
        }

        Map<String, Object> usageMap = new LinkedHashMap<>();
        usageMap.put("promptTokens", usage.getPromptTokens());
        usageMap.put("completionTokens", usage.getCompletionTokens());
        usageMap.put("totalTokens", usage.getTotalTokens());

        Map<String, Object> ok = new LinkedHashMap<>();
        ok.put("ok", true);
        ok.put("analysis", relay.content() != null ? relay.content() : "");
        ok.put("usage", usageMap);
        ok.put("tokenBalance", authCodeService.getRemainingBalance(billTo));
        ok.put("billedLicenseId", billTo);
        return ok;
    }

    private List<AdminErrorLog> resolveEntries(AnalyzeLogsRequest req) {
        List<Long> ids = req.getIds() != null ? req.getIds() : List.of();
        if (!ids.isEmpty()) {
            List<Long> use = ids.size() > MAX_IDS ? ids.subList(0, MAX_IDS) : ids;
            List<AdminErrorLog> found = adminErrorLogRepository.findAllById(use);
            found.sort(Comparator
                    .comparing(AdminErrorLog::getCreatedAt, Comparator.nullsLast(Comparator.naturalOrder()))
                    .reversed());
            return found;
        }
        int p = req.getPage() != null ? req.getPage() : 0;
        int s = req.getSize() != null ? req.getSize() : 25;
        s = Math.max(1, Math.min(MAX_ROWS_PAGE, s));
        p = Math.max(0, p);
        String lic = req.getLicense() != null ? req.getLicense() : "";
        String lv = req.getLevel() != null ? req.getLevel() : "";
        return adminErrorLogService.search(lic, lv, PageRequest.of(p, s)).getContent();
    }

    private String buildUserPayload(List<AdminErrorLog> entries, String question) {
        StringBuilder sb = new StringBuilder();
        sb.append("以下是运行日志摘录（按时间新到旧排列）：\n\n");
        int i = 1;
        for (AdminErrorLog e : entries) {
            String t = e.getCreatedAt() != null ? FMT.format(e.getCreatedAt()) : "—";
            sb.append('[').append(i++).append("] ")
                    .append(t).append(' ')
                    .append(e.getLevel()).append(' ')
                    .append(e.getCategory()).append(' ');
            if (e.getLicenseId() != null && !e.getLicenseId().isBlank()) {
                sb.append("license=").append(e.getLicenseId()).append(' ');
            }
            sb.append("\nmessage: ").append(nullToDash(e.getMessage())).append('\n');
            String det = e.getDetail();
            if (det != null && !det.isBlank()) {
                sb.append("detail: ").append(abbrev(det, MAX_DETAIL_CHARS)).append('\n');
            }
            sb.append('\n');
        }
        if (question != null && !question.isBlank()) {
            sb.append("管理员追问：\n").append(question.trim()).append('\n');
        }
        return sb.toString();
    }

    private Optional<String> validateBillingLicense(String licenseId) {
        Optional<AuthCode> opt = authCodeRepository.findByCode(licenseId.trim());
        if (opt.isEmpty()) {
            return Optional.of("log_analysis_license_not_found");
        }
        AuthCode ac = opt.get();
        if ("REVOKED".equalsIgnoreCase(ac.getStatus())) {
            return Optional.of("log_analysis_license_revoked");
        }
        if (ac.getExpiryDate() != null && Instant.now().isAfter(ac.getExpiryDate())) {
            return Optional.of("log_analysis_license_expired");
        }
        if ("QUOTA_EXHAUSTED".equalsIgnoreCase(ac.getStatus()) || authCodeService.isQuotaExhausted(ac)) {
            return Optional.of("log_analysis_quota_exhausted");
        }
        return Optional.empty();
    }

    private static Map<String, Object> err(String code, String message) {
        Map<String, Object> m = new LinkedHashMap<>();
        m.put("ok", false);
        m.put("error", code);
        if (message != null && !message.isBlank()) {
            m.put("message", message);
        }
        return m;
    }

    private static String nullToDash(String s) {
        return s == null || s.isBlank() ? "—" : s;
    }

    private static String abbrev(String s, int max) {
        if (s == null) {
            return "";
        }
        String t = s.trim();
        if (t.length() <= max) {
            return t;
        }
        return t.substring(0, max) + "…";
    }
}
