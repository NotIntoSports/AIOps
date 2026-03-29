package com.aiops.admin.dto;

import lombok.AllArgsConstructor;
import lombok.Builder;
import lombok.Data;
import lombok.NoArgsConstructor;

@Data
@Builder
@NoArgsConstructor
@AllArgsConstructor
public class AuthResponse {
    private boolean ok;
    private String message;
    private long tokenBalance;
    private String status;
    private String serverMinClientVersion;
}
