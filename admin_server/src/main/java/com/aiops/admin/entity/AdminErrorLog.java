package com.aiops.admin.entity;

import jakarta.persistence.*;
import lombok.*;

import java.time.Instant;

/**
 * 管理台运行日志（原错误日志表名未改）：INFO=中继成功等，WARN/ERROR=异常；按授权码维度查询，不入库敏感凭据。
 */
@Entity
@Table(name = "admin_error_logs")
@Getter
@Setter
@NoArgsConstructor
@AllArgsConstructor
@Builder
public class AdminErrorLog {

    @Id
    @GeneratedValue(strategy = GenerationType.IDENTITY)
    private Long id;

    @Column(nullable = false)
    private Instant createdAt;

    /** INFO / WARN / ERROR */
    @Column(nullable = false, length = 16)
    private String level;

    /** e.g. RELAY_CHAT, RELAY_VISION */
    @Column(nullable = false, length = 48)
    private String category;

    /** License UUID when applicable */
    @Column(length = 64)
    private String licenseId;

    @Column(nullable = false, length = 512)
    private String message;

    @Column(columnDefinition = "TEXT")
    private String detail;
}
