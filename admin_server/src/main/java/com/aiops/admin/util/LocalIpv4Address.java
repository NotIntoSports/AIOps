package com.aiops.admin.util;

import java.net.Inet4Address;
import java.net.InetAddress;
import java.net.NetworkInterface;
import java.net.SocketException;
import java.util.ArrayList;
import java.util.Collections;
import java.util.Comparator;
import java.util.Enumeration;
import java.util.List;

/**
 * 选取本机用于局域网访问的 IPv4（非回环、非链路本地），优先 RFC1918 私网地址。
 * 不依赖 HTTP 请求，与浏览器从哪登录无关。
 */
public final class LocalIpv4Address {

    private LocalIpv4Address() {}

    public static String primaryLanOrNull() {
        List<Inet4Address> priv = new ArrayList<>();
        List<Inet4Address> other = new ArrayList<>();
        try {
            Enumeration<NetworkInterface> en = NetworkInterface.getNetworkInterfaces();
            while (en.hasMoreElements()) {
                NetworkInterface nic = en.nextElement();
                if (!nic.isUp() || nic.isLoopback()) {
                    continue;
                }
                for (InetAddress a : Collections.list(nic.getInetAddresses())) {
                    if (!(a instanceof Inet4Address v4)) {
                        continue;
                    }
                    if (v4.isLoopbackAddress() || v4.isLinkLocalAddress()) {
                        continue;
                    }
                    byte[] b = v4.getAddress();
                    if (isPrivateRfc1918(b)) {
                        priv.add(v4);
                    } else {
                        other.add(v4);
                    }
                }
            }
        } catch (SocketException e) {
            return null;
        }
        Comparator<Inet4Address> cmp = Comparator.comparing(Inet4Address::getHostAddress);
        priv.sort(cmp);
        other.sort(cmp);
        if (!priv.isEmpty()) {
            return priv.get(0).getHostAddress();
        }
        if (!other.isEmpty()) {
            return other.get(0).getHostAddress();
        }
        return null;
    }

    private static boolean isPrivateRfc1918(byte[] b) {
        if (b.length < 2) {
            return false;
        }
        int first = b[0] & 0xff;
        int second = b[1] & 0xff;
        if (first == 10) {
            return true;
        }
        if (first == 172 && second >= 16 && second <= 31) {
            return true;
        }
        return first == 192 && second == 168;
    }
}
