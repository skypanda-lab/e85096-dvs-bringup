# E850-96 OV5647 실습 이미지 빌드 기록

Windows의 WSL2 Ubuntu에서 E850-96용 Linux 5.10 커널과 Debian 12 설치 이미지를 만든 기록이다. OV5647은 CN4에 연결하는 일반 이미지 센서다. 실물 보드에서 Debian 부팅, OV5647 RAW10 프레임 저장, HDMI 연속 출력까지 확인했다.

## 빌드 환경

- 호스트는 Windows의 Ubuntu 26.04.1 LTS (WSL2, x86_64)다.
- 기반 커널은 [Linaro E850-96](https://gitlab.com/Linaro/96boards/e850-96/kernel)의 android-exynos-5.10-linaro 브랜치, 커밋 3b6b9ca5103485746684be1921bc01c0c04c8420이다.
- 컴파일러는 Android Clang 14.0.7 (clang-r450784e)이다. Debian 이미지는 Docker Desktop에서 ARM64 Ubuntu 22.04 컨테이너로 만든다.

## 커널과 Device Tree 빌드

WSL Ubuntu에서 실행한다. 이 문서가 있는 포크 브랜치를 홈의 e85096-dvs-bringup 폴더에 복제한 상태를 기준으로 한다.

~~~bash
sudo apt update
sudo apt install -y git wget build-essential bc bison flex libssl-dev libelf-dev \
  gcc-aarch64-linux-gnu binutils-aarch64-linux-gnu device-tree-compiler \
  dwarves cpio rsync libncurses-dev python-is-python3

git clone --depth 1 --branch android-exynos-5.10-linaro \
  https://gitlab.com/Linaro/96boards/e850-96/kernel.git ~/e850-ov5647-kernel
cd ~/e850-ov5647-kernel
git rev-parse HEAD

mkdir -p ~/e850-ov5647-toolchain
wget -O ~/e850-ov5647-toolchain/clang.tar.gz \
  https://android.googlesource.com/platform/prebuilts/clang/host/linux-x86/+archive/8b0689df9225c41530631f9bd6d7703815f08ae7/clang-r450784e.tar.gz
tar -xzf ~/e850-ov5647-toolchain/clang.tar.gz -C ~/e850-ov5647-toolchain
export PATH="$HOME/e850-ov5647-toolchain/bin:$PATH"
clang --version
~~~

커널 커밋이 위와 일치하는지 확인한 뒤, 센서 드라이버와 CSI 캡처 설정, HDMI 변경을 적용한다. 추가 패치는 SoC Device Tree가 디스플레이 노드를 포함하게 한다. 이 노드가 빠진 상태에서는 HDMI 오버레이를 합칠 때 FDT_ERR_NOTFOUND가 발생했다.

~~~bash
lab="$HOME/e85096-dvs-bringup"
out="$HOME/e850-ov5647-out"
sh "$lab/modules/ov5647-pablo/apply.sh" "$PWD"
sh "$lab/modules/ov5647-pablo/bypass.sh" "$PWD"
sh "$lab/modules/e850-hdmi/apply.sh" "$PWD"
git apply "$lab/tools/linux510/enable-e850-display-dt.patch"

mkdir -p "$out"
scripts/kconfig/merge_config.sh -m -O "$out" \
  arch/arm64/configs/gki_defconfig \
  arch/arm64/configs/s5e3830-base_defconfig \
  arch/arm64/configs/erd3830_t_defconfig \
  arch/arm64/configs/erd3830_t_mali.cfg
scripts/config --file "$out/.config" \
  -e DEVTMPFS -e DEVTMPFS_MOUNT -d KVM -d KVM_S2MPU \
  -e VT -e VT_CONSOLE -e FRAMEBUFFER_CONSOLE \
  -e FRAMEBUFFER_CONSOLE_DETECT_PRIMARY

build=(make O="$out" ARCH=arm64 LLVM=1 LLVM_IAS=1
  CROSS_COMPILE=aarch64-linux-gnu- CROSS_COMPILE_COMPAT=arm-linux-gnueabi-
  TARGET_SOC=s5e3830 KCFLAGS=-D__ANDROID_COMMON_KERNEL__)
"${build[@]}" olddefconfig
"${build[@]}" -j8 Image modules dtbs
~~~

커널 링크 단계에서 python 명령을 찾지 못하는 오류가 발생했다. WSL에서 python-is-python3를 설치한 뒤 같은 빌드 명령을 다시 실행해 해결했다. ARM64 커널 Image와 fimc-is.ko, is-cis-ov5647.ko가 생성됐고, 합친 Device Tree에 ov5647@36이 포함된 것을 확인했다.

## 설치 이미지 생성

Docker Desktop에서 Ubuntu 배포판의 WSL 통합을 켠 다음, WSL Ubuntu에서 실행한다. 첫 명령의 출력은 aarch64여야 한다.

~~~bash
docker run --rm --platform linux/arm64 ubuntu:22.04 uname -m
lab="$HOME/e85096-dvs-bringup"
out="$HOME/e850-ov5647-out"
images="$HOME/e850-ov5647-images"
mkdir -p "$images"

docker run --rm --platform linux/arm64 \
  -v "$out:/o:ro" -v "$lab/tools/linux510:/t:ro" -v "$images:/out" \
  ubuntu:22.04 sh /t/build-bootimg.sh root=PARTLABEL=userdata

(
  set -o pipefail
  docker run --rm --privileged --platform linux/arm64 \
    -v "$out:/o:ro" -v "$lab/tools/linux510:/t:ro" -v "$images:/out" \
    ubuntu:22.04 sh -c \
    'sed "s@ >/dev/null 2>&1@@g" /t/build-rootfs.sh > /tmp/build-rootfs.sh &&
     sh -x /tmp/build-rootfs.sh' 2>&1 | tee "$images/rootfs-build.log"
)
ls -lh "$images/"{boot.img,rootfs.simg}
~~~

첫 실행에서는 Debian 이미지가 생성되지 않았다. 패키지 설치 출력을 표시하고 상세 로그를 남겨 다시 실행한 뒤 Debian 설치와 두 카메라 모듈의 포함을 확인했다. 첫 실행의 종료 원인은 확인되지 않았다. 아래 해시는 초기 이미지 빌드에서 만든 파일을 식별한다. 다시 빌드하면 Debian 패키지와 이미지 메타데이터가 달라질 수 있다.

| 파일 | 바이트 | SHA-256 |
| --- | ---: | --- |
| boot.img | 52,860,928 | 75bd2570f864085191dc85288834c22a0bb636434da414d890612e8033853c96 |
| rootfs.simg | 398,557,704 | 0d50afcd109d279f32fd8246db5af90a3530fef513d5390055772a1be2146daf |

## 2026-11-30 Fastboot 연결과 설치 이미지 준비

공장 Android는 HDMI에서 부팅됐지만 Windows의 USB 장치 목록에 나타나지 않았다. E850-96용 Android-Q 배포 문서는 USB 호스트용 DTBO에서 USB-A가 동작하고 ADB가 꺼진다고 설명한다. 실습 보드의 원래 DTBO를 읽어 확인하지는 않았다. Fastboot로 들어가자 Windows에서 Exynos3830 LK Bootloader (18d1:0002)가 감지됐다. Windows에서 드라이버 미설치 오류가 나서 usbipd-win으로 WSL Ubuntu에 연결했다. [공식 Android 이미지와 USB 역할 설명](https://gitlab.com/LinaroLtd/e850-96/images/-/blob/f617a72a073fc4fabf396969e33f459682299ba6/README) · [Windows 연결 안내](WINDOWS-WSL2-DRIVER-DEV.md)

관리자 PowerShell의 usbipd list에서 18d1:0002 장치의 BUSID를 찾는다. 아래 2-2는 실습 당시 번호다. Ubuntu 터미널을 열어 두고 관리자 PowerShell에서 연결한다.

~~~powershell
usbipd list
usbipd bind --busid 2-2
usbipd attach --wsl --busid 2-2
~~~

WSL Ubuntu에서 보드를 확인하고 실습에 쓰인 fbmini를 빌드한다. 일반 fastboot는 목록 확인에 사용했다. 기록에는 기존 LK가 일반 fastboot의 일부 질의에 응답하지 않아 fbmini를 썼다. [LK와 fbmini 사용 기록](E85096-LINUX510-BOOT.md)

~~~bash
lsusb -d 18d1:0002
sudo fastboot devices
sudo apt install -y libusb-1.0-0-dev
lab="$HOME/e85096-dvs-bringup"
out="$HOME/e850-ov5647-out"
images="$HOME/e850-ov5647-images"
mkdir -p "$images/host-tools"
gcc -Wall -Wextra -O2 -I/usr/include/libusb-1.0 \
  -o "$images/host-tools/fbmini" "$lab/tools/linux510/fbmini.c" -lusb-1.0
sudo "$images/host-tools/fbmini" getvar max-download-size
python3 "$lab/tools/linux510/resparse.py" "$images/rootfs.simg" "$images/rootfs-split.simg"
~~~

이 보드에서 최대 다운로드 크기는 805,306,368바이트였다. resparse.py가 35개 청크를 113개로 바꾸고 가장 큰 FILL 청크를 32 MiB로 제한했다. 펼친 데이터의 SHA-256이 원본과 같았다.

부팅 이미지에 e850-vbus.ko를 추가해 Linux가 J1으로 USB 직렬 콘솔을 제공하도록 했다. 위에서 빌드한 커널과 모듈 디렉토리를 그대로 사용한다.

~~~bash
export PATH="$HOME/e850-ov5647-toolchain/bin:$PATH"
mkdir -p "$out/ext-e850-vbus" "$images/usb-console"
cp "$lab/modules/e850-vbus/Kbuild" "$lab/modules/e850-vbus/e850-vbus.c" "$out/ext-e850-vbus/"
make -C "$HOME/e850-ov5647-kernel" O="$out" ARCH=arm64 LLVM=1 LLVM_IAS=1 \
  CROSS_COMPILE=aarch64-linux-gnu- CROSS_COMPILE_COMPAT=arm-linux-gnueabi- \
  TARGET_SOC=s5e3830 KCFLAGS=-D__ANDROID_COMMON_KERNEL__ M="$out/ext-e850-vbus" modules

docker run --rm --platform linux/arm64 \
  -v "$out:/o:ro" -v "$lab/tools/linux510:/t:ro" -v "$images/usb-console:/out" \
  ubuntu:22.04 sh /t/build-bootimg.sh root=PARTLABEL=userdata
~~~

## 2026-11-30 실물 보드에 Debian 설치

기록 전에 E850-96용 공식 Android-Q 부팅 이미지를 확보하고 공개 저장소의 SHA-256과 대조했다. 공식 복구 이미지는 Android 개인 데이터를 복원하지 않는다. 아래 설치로 기존 Android userdata가 지워지므로 보존할 파일과 복구 경로는 설치 전에 확인한다. [E850-96 공식 Android 복구 파일](https://gitlab.com/LinaroLtd/e850-96/images/-/tree/f617a72a073fc4fabf396969e33f459682299ba6/images)

| 파일 | 바이트 | SHA-256 |
| --- | ---: | --- |
| Linux 부팅 이미지 (USB 콘솔 모듈 포함) | 52,862,976 | bc4df1c6380e14c9d4e4f1cfe2e94bf43cbe36aab7f704d1786daa00e1df0ce4 |
| rootfs-split.simg | 398,558,952 | 76cdee78c46bb938f2f55d57bcb4a76196182faf4ee54681f70fb7391f74b396 |
| 공식 Android boot.img | 24,401,920 | 9c1a1d3fade96c1d49f2483313ab28fc5b0da99a0014338e5c9bcda958a94f0a |

이 실습에서는 대상 보드 한 대만 Fastboot에 연결된 것을 확인한 뒤 다음 순서로 기록했다. 부트로더가 두 기록 작업에 각각 OKAY를 반환했다. e850-vbus.ko, fimc-is.ko, is-cis-ov5647.ko는 설치한 부팅 이미지의 initramfs에서 확인했다.

~~~bash
cd "$images"
sudo ./host-tools/fbmini flash userdata rootfs-split.simg &&
  sudo ./host-tools/fbmini flash boot usb-console/boot.img &&
  sudo ./host-tools/fbmini reboot
~~~

## Windows에서 E850-96의 Debian 셸에 접속

Debian이 부팅되면 J1을 PC에 연결한다. Windows 장치 관리자의 **포트 (COM 및 LPT)**에 USB 직렬 장치가 나타난다. 실습에서는 VID:PID 1d6b:0104로 감지됐고 포트는 COM3이었다. Windows에서 PuTTY를 열고 연결 종류를 **Serial**, 포트를 **COM3**, 속도를 **115200**, 흐름 제어를 **None**으로 설정한다. 포트 번호가 다르면 장치 관리자에 표시된 번호를 사용한다. 연결 후 Enter를 누르면 보드의 root 셸이 표시된다. [PuTTY 직렬 접속 안내](https://the.earth.li/~sgtatham/putty/latest/htmldoc/Chapter3.html#using-serial)

아래 명령부터는 **PuTTY 창의 E850-96 Debian 셸**에서 입력한다.

~~~bash
hostname
cat /etc/debian_version
uname -r
~~~

실습에서 호스트 이름은 e850-96, Debian 버전은 12.15, 커널은 5.10.157-g3b6b9ca51034-dirty였다. Device Tree의 hsi2c@138C0000/ov5647@36과 HDMI 프레임버퍼 /dev/fb0도 확인했다.

## 2026-11-30 OV5647 캡처와 HDMI 출력 확인

실습 보드의 Debian 셸에서 드라이버를 올리고 640×480 RAW10 프레임 한 장을 저장한 뒤 RGB로 변환했다.

~~~bash
modprobe fimc-is
modprobe is-cis-ov5647
ls -l /dev/video102 /dev/video214
ov5647-cap.py -W 640 -H 480 -n 1 -o /tmp/ov5647
raw10-view.py /tmp/ov5647_0.raw --no-fb -o /tmp/ov5647_0.ppm
~~~

- 두 V4L2 노드를 열고 STREAMON에 성공했다. VC0에서 프레임 한 장을 받았고 RAW 파일은 768,000바이트였다. V4L2 bytesused는 0으로 표시됐지만 RAW 변환 결과는 640×480 RGB 이미지였고 실제 장면을 확인했다. RAW 픽셀 값은 31~1,023이었다.
- RAW와 PPM을 USB 직렬 콘솔로 PC에 옮겨 보드와 SHA-256이 같은 것을 확인했다.

HDMI 화면에서 연속 출력은 아래 명령으로 시험했다.

~~~bash
ov5647-cap.py --live -W 640 -H 480 -n 120 -b 8
~~~

~~~text
live: 30 frames, 53.0 fps
live: 60 frames, 58.1 fps
live: 90 frames, 58.1 fps
live: 120 frames, 58.6 fps
stopped after 6.3 s, 120 VC0 frame(s)
~~~

연속 출력 시험은 종료 코드 0으로 끝났다. 계속 표시하려면 120 대신 0을 사용하고, 멈출 때는 직렬 터미널에서 Ctrl+C를 누른다.
