package com.aiops.admin.dto;

import lombok.AllArgsConstructor;
import lombok.Builder;
import lombok.Data;
import lombok.NoArgsConstructor;

@Data
@Builder
@NoArgsConstructor
@AllArgsConstructor
public class ServerAssetDto {
    private Long id;
    private String alias;
    private String ip;
    private int port;
    private String username;
    /** Decrypted password for same client (licenseId+MAC) sync only; never log. */
    private String password;
}
