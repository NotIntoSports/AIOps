package com.aiops.admin.service;

import com.aiops.admin.entity.AdminErrorLog;
import com.aiops.admin.repo.AdminErrorLogRepository;
import lombok.RequiredArgsConstructor;
import org.springframework.data.domain.Page;
import org.springframework.data.domain.Pageable;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.time.Instant;

@Service
@RequiredArgsConstructor
public class AdminErrorLogService {

    private static final int MAX_MSG = 500;
    private static final int MAX_DETAIL = 32000;

    private final AdminErrorLogRepository repository;

    @Transactional
    public void recordWarn(String category, String licenseId, String message, String detail) {
        save("WARN", category, licenseId, message, detail);
    }

    @Transactional
    public void recordError(String category, String licenseId, String message, String detail) {
        save("ERROR", category, licenseId, message, detail);
    }

    /** 成功中继等运行态事件，供管理台「运行日志」与失败记录统一查看。 */
    @Transactional
    public void recordInfo(String category, String licenseId, String message, String detail) {
        save("INFO", category, licenseId, message, detail);
    }

    private void save(String level, String category, String licenseId, String message, String detail) {
        Instant now = Instant.now();
        String lic = licenseId != null ? licenseId.trim() : "";
        if (lic.length() > 64) {
            lic = lic.substring(0, 64);
        }
        String msg = abbrev(message, MAX_MSG);
        String det = detail == null || detail.isBlank() ? null : abbrev(detail, MAX_DETAIL);
        String cat = category == null ? "UNKNOWN" : category.trim();
        if (cat.length() > 48) {
            cat = cat.substring(0, 48);
        }
        AdminErrorLog row = AdminErrorLog.builder()
                .createdAt(now)
                .level(level)
                .category(cat)
                .licenseId(lic.isEmpty() ? null : lic)
                .message(msg)
                .detail(det)
                .build();
        repository.save(row);
    }

    public Page<AdminErrorLog> search(String licenseFragment, String level, Pageable pageable) {
        String l = licenseFragment != null ? licenseFragment.trim() : "";
        String lv = level != null ? level.trim().toUpperCase() : "";
        if (!lv.isEmpty() && !"ERROR".equals(lv) && !"WARN".equals(lv) && !"INFO".equals(lv)) {
            lv = "";
        }
        return repository.search(l, lv, pageable);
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
