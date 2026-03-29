package com.aiops.admin.dto;

import lombok.AllArgsConstructor;
import lombok.Builder;
import lombok.Data;
import lombok.NoArgsConstructor;

@Data
@Builder
@NoArgsConstructor
@AllArgsConstructor
public class VisionResponse {
    private boolean ok;
    private String message;
    private String content;
    private UsageDto usage;
    private long tokenBalance;
}
