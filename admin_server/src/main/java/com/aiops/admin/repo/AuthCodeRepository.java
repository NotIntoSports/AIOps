package com.aiops.admin.repo;

import com.aiops.admin.entity.AuthCode;
import org.springframework.data.jpa.repository.JpaRepository;

import java.util.List;
import java.util.Optional;

public interface AuthCodeRepository extends JpaRepository<AuthCode, Long> {

    Optional<AuthCode> findByCode(String code);

    List<AuthCode> findAllByOrderByIdDesc();
}
