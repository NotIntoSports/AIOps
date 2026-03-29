package com.aiops.admin.entity;

import jakarta.persistence.*;
import lombok.*;

/**
 * 云端服务器资产索引。安全红线：禁止存储 password / sshKey。
 */
@Entity
@Table(name = "server_assets")
@Getter
@Setter
@NoArgsConstructor
@AllArgsConstructor
@Builder
public class ServerAsset {

    @Id
    @GeneratedValue(strategy = GenerationType.IDENTITY)
    private Long id;

    @ManyToOne(optional = false, fetch = FetchType.LAZY)
    @JoinColumn(name = "auth_code_id", nullable = false)
    private AuthCode authCode;

    @Column(nullable = false, length = 128)
    private String alias;

    @Column(nullable = false, length = 64)
    private String ip;

    @Column(nullable = false)
    @Builder.Default
    private int port = 22;

    @Column(nullable = false, length = 128)
    private String username;
}
