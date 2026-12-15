#!/bin/bash
set -e

echo "Step 2: Check Python dependencies"
python3 -c "import ssl, http.client, PIL.Image"

echo "Step 3: Clone repo"
rm -rf /root/calc
git clone https://github.com/evan-sie/calc.git /root/calc

echo "Step 4: Copy files"
cp /root/calc/casio_ai.py /root/casio_ai.py
cp /root/calc/photo_history.py /root/photo_history.py
cp /root/calc/responses_client.py /root/responses_client.py
cp /root/calc/wifi_manager.py /root/wifi_manager.py
cp /root/calc/run_ai.sh /root/run_ai.sh
cp /root/calc/cyberdeck_boot.sh /root/cyberdeck_boot.sh
cp /root/calc/restart_ai.sh /root/restart_ai.sh
cp /root/calc/autostart_cyberdeck.sh /root/autostart_cyberdeck.sh

mkdir -p /root/.config/sway
cp /root/calc/config/sway/config /root/.config/sway/config

mkdir -p /root/.config/wayvnc
cp /root/calc/config/wayvnc/config /root/.config/wayvnc/config

cp /root/calc/systemd/cyberdeck.service /etc/systemd/system/cyberdeck.service
cp /root/calc/systemd/wifi-ensure.service /etc/systemd/system/wifi-ensure.service
cp /root/calc/systemd/wifi-ensure.timer /etc/systemd/system/wifi-ensure.timer
cp /root/calc/systemd/calc-wifi-dhcp.service /etc/systemd/system/calc-wifi-dhcp.service

mkdir -p /root/cg-virtual-monitor
cp -r /root/calc/cg-virtual-monitor/vnc-client /root/cg-virtual-monitor/

echo "Step 5: Make scripts executable"
chmod +x /root/casio_ai.py /root/run_ai.sh /root/cyberdeck_boot.sh /root/restart_ai.sh /root/autostart_cyberdeck.sh

echo "Step 8: Build the VNC bridge"
cd /root/cg-virtual-monitor/vnc-client
mkdir -p build
cd build
cmake -DCMAKE_C_FLAGS=-O2 ..
make -j2 || {
    echo "Build failed, attempting to build fxSDK/libfxlink..."
    cd /root
    rm -rf Fx-SDK
    git clone https://github.com/lephe/Fx-SDK.git
    cd Fx-SDK
    cmake -B build -DCMAKE_INSTALL_PREFIX=/usr/local -DFXLINK_DISABLE_UDISKS2=1
    make -C build -j2
    make -C build install
    
    echo "Retrying VNC bridge build..."
    cd /root/cg-virtual-monitor/vnc-client/build
    cmake -DCMAKE_C_FLAGS=-O2 ..
    make -j2
}

echo "Step 9: Reload and enable services"
systemctl daemon-reload
systemctl enable cyberdeck.service
systemctl disable wifi-ensure.service || true
systemctl enable --now wifi-ensure.timer

echo "Step 10: Start service"
systemctl restart cyberdeck.service

echo "Setup complete."
