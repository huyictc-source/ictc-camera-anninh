/*
 * ICTC Camera An Ninh AI — Firmware mau cam bien song Wi-Fi CSI cho ESP32-S3
 * Phan cung: ESP32-S3 DevKitC (~180.000d) + Router Wi-Fi san co.
 *
 * Huong dan nap nhanh (Arduino IDE 2.x + Board "ESP32S3 Dev Module"):
 * 1. Sua WIFI_SSID va WIFI_PASS ben duoi thanh mang Wi-Fi phong ICTC.
 * 2. Chon cong COM, toc do nap 921600 -> bam Upload.
 * 3. Cam cong USB cua ESP32-S3 vao may tinh chay ICTC Camera An Ninh AI v3.3.0
 *    -> mo muc "Radar Song Wi-Fi (CSI)" -> chon "USB Serial (ESP32-S3)" + chon cong COM!
 */

#include <WiFi.h>
#include "esp_wifi.h"

const char* WIFI_SSID = "TEN_WIFI_ICTC";
const char* WIFI_PASS = "MAT_KHAU_WIFI";

void wifi_csi_rx_cb(void* ctx, wifi_csi_info_t* info) {
  if (!info || !info->buf || info->len <= 0) return;

  // Xuat dung chuan CSI_DATA cua Espressif de app/wifi_csi.py doc truc tiep
  Serial.printf("CSI_DATA,CSI_DATA,%02X:%02X:%02X:%02X:%02X:%02X,%d,%d,%d,[",
                info->mac[0], info->mac[1], info->mac[2],
                info->mac[3], info->mac[4], info->mac[5],
                info->rx_ctrl.rssi, info->rx_ctrl.rate, info->len);

  int8_t* data = info->buf;
  for (int i = 0; i < info->len; i++) {
    Serial.print(data[i]);
    if (i < info->len - 1) Serial.print(",");
  }
  Serial.println("]");
}

void setup() {
  Serial.begin(921600);
  delay(500);

  WiFi.mode(WIFI_STA);
  WiFi.begin(WIFI_SSID, WIFI_PASS);
  while (WiFi.status() != WL_CONNECTED) {
    delay(300);
  }

  wifi_csi_config_t csi_cfg = {};
  csi_cfg.lltf_en = true;
  csi_cfg.htltf_en = true;
  csi_cfg.stbc_htltf2_en = true;
  csi_cfg.ltf_merge_en = true;
  csi_cfg.channel_filter_en = true;
  csi_cfg.manu_scale = false;

  esp_wifi_set_csi_config(&csi_cfg);
  esp_wifi_set_csi_rx_cb(&wifi_csi_rx_cb, NULL);
  esp_wifi_set_csi(true);
}

void loop() {
  // Gui goi UDP/Ping nhe toi Gateway moi 20ms de Router phan hoi goi Wi-Fi lien tuc (~50 Hz)
  WiFiUDP udp;
  udp.beginPacket(WiFi.gatewayIP(), 3333);
  udp.write((const uint8_t*)"ICTC_CSI", 8);
  udp.endPacket();
  delay(20);
}
