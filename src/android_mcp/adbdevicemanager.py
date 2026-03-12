import os
import re
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from typing import List, Dict, Optional

import pytesseract
from PIL import Image as PILImage
from ppadb.client import Client as AdbClient


class AdbDeviceManager:
    def __init__(self, device_name: str | None = None, exit_on_error: bool = True) -> None:
        """
        初始化 ADB 设备管理器

        参数:
            device_name: 可选的设备名称/序列号。
                         如果为 None，当只有一个设备连接时会自动选择。
            exit_on_error: 设备初始化失败时是否退出程序
        """
        if not self.check_adb_installed():
            error_msg = "adb 未安装或不在 PATH 中。请安装 adb 并确保其在 PATH 环境变量中。"
            if exit_on_error:
                print(error_msg, file=sys.stderr)
                sys.exit(1)
            else:
                raise RuntimeError(error_msg)

        available_devices = self.get_available_devices()
        if not available_devices:
            error_msg = "没有已连接的设备。请连接设备后重试。"
            if exit_on_error:
                print(error_msg, file=sys.stderr)
                sys.exit(1)
            else:
                raise RuntimeError(error_msg)

        selected_device_name: str | None = None

        if device_name:
            if device_name not in available_devices:
                error_msg = f"未找到设备 {device_name}。可用设备: {available_devices}"
                if exit_on_error:
                    print(error_msg, file=sys.stderr)
                    sys.exit(1)
                else:
                    raise RuntimeError(error_msg)
            selected_device_name = device_name
        else:  # 未提供设备名称，尝试自动选择
            if len(available_devices) == 1:
                selected_device_name = available_devices[0]
                print(f"未指定设备，已自动选择: {selected_device_name}")
            elif len(available_devices) > 1:
                error_msg = f"检测到多个已连接设备: {available_devices}。请在 config.yaml 中指定设备或仅连接一个设备。"
                if exit_on_error:
                    print(error_msg, file=sys.stderr)
                    sys.exit(1)
                else:
                    raise RuntimeError(error_msg)

        # 初始化设备连接
        self.device = AdbClient().device(selected_device_name)

    @staticmethod
    def check_adb_installed() -> bool:
        """检查系统是否已安装 ADB。"""
        try:
            subprocess.run(["adb", "version"], check=True,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            return True
        except (subprocess.CalledProcessError, FileNotFoundError):
            return False

    @staticmethod
    def get_available_devices() -> list[str]:
        """获取可用设备列表。"""
        return [device.serial for device in AdbClient().devices()]

    def get_packages(self) -> str:
        """获取设备上所有已安装的包名。"""
        command = "pm list packages"
        packages = self.device.shell(command).strip().split("\n")
        result = [package[8:] for package in packages if package.startswith("package:")]
        output = "\n".join(result)
        return output

    def get_package_action_intents(self, package_name: str) -> list[str]:
        """
        获取指定包的 Activity Resolver Table 中所有非数据 Action。

        参数:
            package_name: 要查询的包名
        返回:
            非数据 Action 列表
        """
        command = f"dumpsys package {package_name}"
        output = self.device.shell(command)

        resolver_table_start = output.find("Activity Resolver Table:")
        if resolver_table_start == -1:
            return []
        resolver_section = output[resolver_table_start:]

        non_data_start = resolver_section.find("\n  Non-Data Actions:")
        if non_data_start == -1:
            return []

        section_end = resolver_section[non_data_start:].find("\n\n")
        if section_end == -1:
            non_data_section = resolver_section[non_data_start:]
        else:
            non_data_section = resolver_section[
                non_data_start: non_data_start + section_end
            ]

        actions = []
        for line in non_data_section.split("\n"):
            line = line.strip()
            if line.startswith("android.") or line.startswith("com."):
                actions.append(line)

        return actions

    def execute_adb_shell_command(self, command: str) -> str:
        """
        执行 ADB shell 命令并返回输出。

        参数:
            command: 要执行的 ADB shell 命令
        返回:
            命令输出结果
        """
        if command.startswith("adb shell "):
            command = command[10:]
        elif command.startswith("adb "):
            command = command[4:]
        result = self.device.shell(command)
        return result

    def _take_device_screenshot(self) -> str:
        """
        从设备截取屏幕截图并拉取到本地临时目录。

        返回:
            本地截图临时文件路径
        """
        remote_path = "/sdcard/screenshot.png"
        local_path = os.path.join(tempfile.gettempdir(), "android_mcp_screenshot.png")
        self.device.shell(f"screencap -p {remote_path}")
        self.device.pull(remote_path, local_path)
        self.device.shell(f"rm {remote_path}")
        return local_path

    def take_screenshot(self) -> str:
        """
        截取设备屏幕截图并压缩保存到临时目录。

        返回:
            压缩后截图的文件路径
        """
        local_path = self._take_device_screenshot()
        compressed_path = os.path.join(tempfile.gettempdir(), "android_mcp_compressed_screenshot.png")

        try:
            with PILImage.open(local_path) as img:
                width, height = img.size
                new_width = int(width * 0.3)
                new_height = int(height * 0.3)
                resized_img = img.resize(
                    (new_width, new_height), PILImage.Resampling.LANCZOS
                )
                resized_img.save(compressed_path, "PNG", quality=85, optimize=True)
        finally:
            if os.path.exists(local_path) and local_path != compressed_path:
                os.remove(local_path)

        return compressed_path

    def ocr_on_screenshot(self, search_string: Optional[str] = None, confidence_threshold: float = 60.0) -> List[Dict]:
        """
        对设备截图执行 OCR 识别并返回文本位置信息。

        参数:
            search_string: 要搜索的文本（如果为 None，返回所有识别到的文本）
            confidence_threshold: OCR 最低置信度阈值 0-100
        返回:
            包含文本匹配结果及坐标的字典列表
        """
        local_path = self._take_device_screenshot()

        try:
            image = PILImage.open(local_path)
            ocr_data = pytesseract.image_to_data(image, output_type=pytesseract.Output.DICT)
            image.close()

            results = []
            for i in range(len(ocr_data['text'])):
                text = ocr_data['text'][i].strip()
                confidence = float(ocr_data['conf'][i])

                if confidence < confidence_threshold or not text:
                    continue

                if search_string is None:
                    include_text = True
                else:
                    include_text = search_string.lower() in text.lower()

                if include_text:
                    left = ocr_data['left'][i]
                    top = ocr_data['top'][i]
                    width = ocr_data['width'][i]
                    height = ocr_data['height'][i]
                    center_x = left + width // 2
                    center_y = top + height // 2

                    result = {
                        "text": text,
                        "center_x": center_x,
                        "center_y": center_y,
                        "confidence": confidence,
                        "bbox": {"left": left, "top": top, "width": width, "height": height}
                    }
                    results.append(result)

            return results
        except Exception as e:
            raise Exception(f"OCR 处理出错: {str(e)}")
        finally:
            if os.path.exists(local_path):
                os.remove(local_path)

    def get_uilayout(self) -> str:
        """
        获取当前界面中可点击元素的信息。

        返回:
            可点击元素属性的格式化列表字符串
        """
        remote_dump_path = "/sdcard/window_dump.xml"
        local_dump_path = os.path.join(tempfile.gettempdir(), "android_mcp_window_dump.xml")

        self.device.shell("uiautomator dump")
        self.device.pull(remote_dump_path, local_dump_path)
        self.device.shell(f"rm {remote_dump_path}")

        try:
            tree = ET.parse(local_dump_path)
            root = tree.getroot()

            clickable_elements = []
            for element in root.findall(".//node[@clickable='true']"):
                text = element.get("text", "")
                content_desc = element.get("content-desc", "")
                bounds = element.get("bounds", "")

                if text or content_desc:
                    center = self._calculate_bounds_center(bounds)
                    element_info = "可点击元素:"
                    if text:
                        element_info += f"\n  文本: {text}"
                    if content_desc:
                        element_info += f"\n  描述: {content_desc}"
                    element_info += f"\n  边界: {bounds}"
                    if center:
                        element_info += f"\n  中心: ({center[0]}, {center[1]})"
                    clickable_elements.append(element_info)

            if not clickable_elements:
                return "未找到带有文本或描述的可点击元素"
            else:
                return "\n\n".join(clickable_elements)
        except ET.ParseError as e:
            return f"解析 UI 布局 XML 失败: {str(e)}"
        finally:
            if os.path.exists(local_dump_path):
                os.remove(local_dump_path)

    @staticmethod
    def _calculate_bounds_center(bounds_str: str) -> Optional[tuple]:
        """
        计算边界字符串的中心坐标。

        参数:
            bounds_str: 格式为 "[x1,y1][x2,y2]" 的边界字符串
        返回:
            (center_x, center_y) 元组，解析失败返回 None
        """
        matches = re.findall(r"\[(\d+),(\d+)\]", bounds_str)
        if len(matches) == 2:
            x1, y1 = map(int, matches[0])
            x2, y2 = map(int, matches[1])
            center_x = (x1 + x2) // 2
            center_y = (y1 + y2) // 2
            return center_x, center_y
        return None

    # ========== 高优先级：自动化核心操作 ==========

    def tap(self, x: int, y: int) -> str:
        """
        点击指定坐标。

        参数:
            x: 横坐标
            y: 纵坐标
        返回:
            执行结果
        """
        result = self.device.shell(f"input tap {x} {y}")
        return result or f"已点击坐标 ({x}, {y})"

    def swipe(self, x1: int, y1: int, x2: int, y2: int, duration: int = 300) -> str:
        """
        从一个坐标滑动到另一个坐标。

        参数:
            x1: 起始横坐标
            y1: 起始纵坐标
            x2: 结束横坐标
            y2: 结束纵坐标
            duration: 滑动持续时间（毫秒）
        返回:
            执行结果
        """
        result = self.device.shell(f"input swipe {x1} {y1} {x2} {y2} {duration}")
        return result or f"已从 ({x1}, {y1}) 滑动到 ({x2}, {y2})，耗时 {duration}ms"

    def input_text(self, text: str) -> str:
        """
        在当前焦点输入框中输入文本。

        参数:
            text: 要输入的文本（空格会被自动转义）
        返回:
            执行结果
        """
        escaped_text = text.replace(" ", "%s").replace("&", "\\&").replace("<", "\\<").replace(">", "\\>").replace("'", "\\'").replace('"', '\\"')
        result = self.device.shell(f"input text '{escaped_text}'")
        return result or f"已输入文本: {text}"

    def press_key(self, keycode: str) -> str:
        """
        发送按键事件。

        参数:
            keycode: 按键代码，如 KEYCODE_HOME, KEYCODE_BACK, KEYCODE_ENTER 等。
                     也可以直接传数字或简写如 HOME/BACK。
        返回:
            执行结果
        """
        if not keycode.isdigit() and not keycode.startswith("KEYCODE_"):
            keycode = f"KEYCODE_{keycode.upper()}"
        result = self.device.shell(f"input keyevent {keycode}")
        return result or f"已发送按键: {keycode}"

    def launch_app(self, package_name: str) -> str:
        """
        启动指定应用。

        参数:
            package_name: 应用包名
        返回:
            执行结果
        """
        result = self.device.shell(
            f"monkey -p {package_name} -c android.intent.category.LAUNCHER 1"
        )
        if "No activities found" in result:
            return f"未找到应用 {package_name} 的启动 Activity"
        return result or f"已启动应用: {package_name}"

    def stop_app(self, package_name: str) -> str:
        """
        强制停止指定应用。

        参数:
            package_name: 应用包名
        返回:
            执行结果
        """
        result = self.device.shell(f"am force-stop {package_name}")
        return result or f"已强制停止应用: {package_name}"

    def get_current_activity(self) -> str:
        """
        获取当前前台 Activity 信息。

        返回:
            当前前台的包名和 Activity 名称
        """
        result = self.device.shell('dumpsys activity activities | grep -E "ResumedActivity|mResumedActivity"')
        if result and result.strip():
            match = re.search(r'(\S+/\.\S+)', result)
            if match:
                return match.group(1)
            match = re.search(r'(\S+/\S+)', result)
            if match:
                return match.group(1)

        result = self.device.shell("dumpsys window | grep mCurrentFocus")
        if result and result.strip():
            match = re.search(r'(\S+/\S+)\}', result)
            if match:
                return match.group(1)

        return "无法获取当前 Activity"

    # ========== 中优先级：设备信息与文件管理 ==========

    def get_device_info(self) -> dict:
        """
        获取设备基础信息。

        返回:
            包含设备型号、系统版本、分辨率等信息的字典
        """
        info = {}
        props = {
            "型号": "ro.product.model",
            "品牌": "ro.product.brand",
            "制造商": "ro.product.manufacturer",
            "Android版本": "ro.build.version.release",
            "SDK版本": "ro.build.version.sdk",
            "设备序列号": "ro.serialno",
        }
        for label, prop in props.items():
            value = self.device.shell(f"getprop {prop}").strip()
            info[label] = value

        size_output = self.device.shell("wm size").strip()
        if "Physical size:" in size_output:
            info["屏幕分辨率"] = size_output.split("Physical size:")[-1].strip()
        elif "Override size:" in size_output:
            info["屏幕分辨率"] = size_output.split("Override size:")[-1].strip()
        else:
            info["屏幕分辨率"] = size_output

        density_output = self.device.shell("wm density").strip()
        if "Physical density:" in density_output:
            info["屏幕密度"] = density_output.split("Physical density:")[-1].strip()
        else:
            info["屏幕密度"] = density_output

        return info

    def push_file(self, local_path: str, remote_path: str) -> str:
        """
        推送本地文件到设备。

        参数:
            local_path: 本地文件路径
            remote_path: 设备目标路径
        返回:
            执行结果
        """
        if not os.path.exists(local_path):
            return f"本地文件不存在: {local_path}"
        try:
            self.device.push(local_path, remote_path)
            return f"已推送 {local_path} -> {remote_path}"
        except Exception as e:
            return f"推送文件失败: {str(e)}"

    def pull_file(self, remote_path: str, local_path: str) -> str:
        """
        从设备拉取文件到本地。

        参数:
            remote_path: 设备文件路径
            local_path: 本地保存路径
        返回:
            执行结果
        """
        try:
            self.device.pull(remote_path, local_path)
            return f"已拉取 {remote_path} -> {local_path}"
        except Exception as e:
            return f"拉取文件失败: {str(e)}"

    def install_apk(self, apk_path: str) -> str:
        """
        安装 APK 到设备。

        参数:
            apk_path: APK 文件的本地路径
        返回:
            安装结果
        """
        if not os.path.exists(apk_path):
            return f"APK 文件不存在: {apk_path}"
        try:
            result = self.device.install(apk_path)
            return f"APK 安装成功: {apk_path}" if result else f"APK 安装完成: {apk_path}"
        except Exception as e:
            return f"APK 安装失败: {str(e)}"

    def uninstall_app(self, package_name: str) -> str:
        """
        卸载指定应用。

        参数:
            package_name: 应用包名
        返回:
            卸载结果
        """
        try:
            result = self.device.uninstall(package_name)
            return f"已卸载应用: {package_name}" if result else f"卸载操作完成: {package_name}"
        except Exception as e:
            return f"卸载失败: {str(e)}"

    def get_battery_info(self) -> dict:
        """
        获取设备电池信息。

        返回:
            包含电池电量、状态、温度等信息的字典
        """
        output = self.device.shell("dumpsys battery")
        info = {}
        status_map = {"1": "未知", "2": "充电中", "3": "放电中", "4": "未充电", "5": "已充满"}
        health_map = {"1": "未知", "2": "良好", "3": "过热", "4": "已损坏", "5": "过压", "6": "未知故障", "7": "低温"}

        for line in output.strip().split("\n"):
            line = line.strip()
            if ":" in line:
                key, _, value = line.partition(":")
                key = key.strip()
                value = value.strip()
                if key == "level":
                    info["电量"] = f"{value}%"
                elif key == "status":
                    info["状态"] = status_map.get(value, value)
                elif key == "health":
                    info["健康度"] = health_map.get(value, value)
                elif key == "temperature":
                    try:
                        info["温度"] = f"{int(value) / 10}°C"
                    except ValueError:
                        info["温度"] = value
                elif key == "voltage":
                    try:
                        info["电压"] = f"{int(value) / 1000}V"
                    except ValueError:
                        info["电压"] = value
                elif key == "technology":
                    info["电池技术"] = value

        return info

    # ========== 低优先级：进阶能力 ==========

    def record_screen(self, duration: int = 10, local_path: str = "") -> str:
        """
        录制设备屏幕。

        参数:
            duration: 录制时长（秒），最大 180 秒
            local_path: 本地保存路径，为空则保存到临时目录
        返回:
            执行结果
        """
        duration = min(duration, 180)
        if not local_path:
            local_path = os.path.join(tempfile.gettempdir(), "android_mcp_screen_record.mp4")
        remote_path = "/sdcard/screen_record.mp4"
        try:
            self.device.shell(f"screenrecord --time-limit {duration} {remote_path}")
            self.device.pull(remote_path, local_path)
            self.device.shell(f"rm {remote_path}")
            return f"已录制 {duration} 秒屏幕视频，保存到: {local_path}"
        except Exception as e:
            return f"录屏失败: {str(e)}"

    def get_logcat(self, filter_expr: str = "", lines: int = 100) -> str:
        """
        获取设备日志。

        参数:
            filter_expr: logcat 过滤表达式，如 "ActivityManager:I *:S"
            lines: 获取的日志行数
        返回:
            日志内容
        """
        cmd = f"logcat -d -t {lines}"
        if filter_expr:
            cmd += f" {filter_expr}"
        result = self.device.shell(cmd)
        return result

    def set_wifi(self, enable: bool) -> str:
        """
        开启或关闭 WiFi。

        参数:
            enable: True 开启，False 关闭
        返回:
            执行结果
        """
        action = "enable" if enable else "disable"
        result = self.device.shell(f"svc wifi {action}")
        state = "开启" if enable else "关闭"
        return result or f"已{state} WiFi"

    def long_press(self, x: int, y: int, duration: int = 1000) -> str:
        """
        长按指定坐标。

        参数:
            x: 横坐标
            y: 纵坐标
            duration: 长按持续时间（毫秒），默认 1000ms
        返回:
            执行结果
        """
        result = self.device.shell(f"input swipe {x} {y} {x} {y} {duration}")
        return result or f"已长按坐标 ({x}, {y})，持续 {duration}ms"

    def wait_for_element(self, text: str, timeout: int = 10, interval: float = 1.0) -> dict:
        """
        等待指定文本的元素出现在界面上。

        参数:
            text: 要等待的元素文本
            timeout: 超时时间（秒）
            interval: 检查间隔（秒）
        返回:
            包含是否找到及元素信息的字典
        """
        start_time = time.time()

        while time.time() - start_time < timeout:
            try:
                remote_dump_path = "/sdcard/window_dump.xml"
                local_dump_path = os.path.join(tempfile.gettempdir(), "android_mcp_wait_dump.xml")

                self.device.shell("uiautomator dump")
                self.device.pull(remote_dump_path, local_dump_path)
                self.device.shell(f"rm {remote_dump_path}")

                try:
                    tree = ET.parse(local_dump_path)
                    root = tree.getroot()

                    for element in root.iter("node"):
                        elem_text = element.get("text", "")
                        content_desc = element.get("content-desc", "")
                        if text.lower() in elem_text.lower() or text.lower() in content_desc.lower():
                            bounds = element.get("bounds", "")
                            center = self._calculate_bounds_center(bounds)
                            return {
                                "found": True,
                                "text": elem_text,
                                "content_desc": content_desc,
                                "bounds": bounds,
                                "center": center,
                                "elapsed": round(time.time() - start_time, 2)
                            }
                except ET.ParseError:
                    pass
                finally:
                    if os.path.exists(local_dump_path):
                        os.remove(local_dump_path)
            except Exception:
                pass

            time.sleep(interval)

        return {
            "found": False,
            "text": text,
            "elapsed": timeout,
            "message": f"等待 {timeout} 秒后未找到包含 \"{text}\" 的元素"
        }

    # ========== 新增功能 ==========

    @staticmethod
    def list_devices() -> list[dict]:
        """
        列出所有已连接的设备及其状态。

        返回:
            设备信息字典列表
        """
        devices = []
        try:
            result = subprocess.run(
                ["adb", "devices", "-l"],
                capture_output=True, text=True, check=True
            )
            for line in result.stdout.strip().split("\n")[1:]:
                line = line.strip()
                if not line:
                    continue
                parts = line.split()
                if len(parts) >= 2:
                    device_info = {
                        "serial": parts[0],
                        "status": parts[1],
                    }
                    # 解析额外属性如 model:xxx device:xxx
                    for part in parts[2:]:
                        if ":" in part:
                            k, v = part.split(":", 1)
                            device_info[k] = v
                    devices.append(device_info)
        except Exception as e:
            return [{"error": str(e)}]
        return devices

    def clear_app_data(self, package_name: str) -> str:
        """
        清除指定应用的所有数据。

        参数:
            package_name: 应用包名
        返回:
            执行结果
        """
        result = self.device.shell(f"pm clear {package_name}")
        if "Success" in result:
            return f"已清除应用数据: {package_name}"
        return f"清除应用数据失败: {result.strip()}"

    def start_activity(self, package_name: str, activity_name: str, extras: str = "") -> str:
        """
        启动指定的 Activity。

        参数:
            package_name: 应用包名
            activity_name: Activity 类名（可以是简写如 .MainActivity）
            extras: 额外参数，如 '-e key value --ei intKey 1'
        返回:
            执行结果
        """
        component = f"{package_name}/{activity_name}"
        cmd = f"am start -n {component}"
        if extras and extras.strip():
            cmd += f" {extras.strip()}"
        result = self.device.shell(cmd)
        if "Error" in result:
            return f"启动 Activity 失败: {result.strip()}"
        return result.strip() or f"已启动 Activity: {component}"

    def open_url(self, url: str) -> str:
        """
        通过 am start 打开 URL。

        参数:
            url: 要打开的 URL
        返回:
            执行结果
        """
        result = self.device.shell(f"am start -a android.intent.action.VIEW -d '{url}'")
        if "Error" in result:
            return f"打开 URL 失败: {result.strip()}"
        return result.strip() or f"已打开 URL: {url}"

    def grant_permission(self, package_name: str, permission: str) -> str:
        """
        授予应用运行时权限。

        参数:
            package_name: 应用包名
            permission: 权限名称，如 android.permission.CAMERA
        返回:
            执行结果
        """
        result = self.device.shell(f"pm grant {package_name} {permission}")
        return result.strip() or f"已授予权限: {package_name} <- {permission}"

    def revoke_permission(self, package_name: str, permission: str) -> str:
        """
        撤销应用运行时权限。

        参数:
            package_name: 应用包名
            permission: 权限名称，如 android.permission.CAMERA
        返回:
            执行结果
        """
        result = self.device.shell(f"pm revoke {package_name} {permission}")
        return result.strip() or f"已撤销权限: {package_name} <- {permission}"

    def double_tap(self, x: int, y: int, interval: int = 100) -> str:
        """
        双击指定坐标。

        参数:
            x: 横坐标
            y: 纵坐标
            interval: 两次点击间隔（毫秒），默认 100ms
        返回:
            执行结果
        """
        self.device.shell(f"input tap {x} {y}")
        time.sleep(interval / 1000.0)
        self.device.shell(f"input tap {x} {y}")
        return f"已双击坐标 ({x}, {y})"

    def pinch_zoom(self, cx: int, cy: int, scale: float = 2.0, duration: int = 500) -> str:
        """
        在指定中心点执行缩放手势。

        参数:
            cx: 中心横坐标
            cy: 中心纵坐标
            scale: 缩放比例，>1 为放大，<1 为缩小
            duration: 手势持续时间（毫秒）
        返回:
            执行结果
        """
        offset = 100
        if scale > 1:
            # 放大：两指从中心向外扩展
            x1_start, y1_start = cx - 10, cy - 10
            x1_end, y1_end = cx - int(offset * scale), cy - int(offset * scale)
            x2_start, y2_start = cx + 10, cy + 10
            x2_end, y2_end = cx + int(offset * scale), cy + int(offset * scale)
        else:
            # 缩小：两指从外向中心收拢
            x1_start, y1_start = cx - offset, cy - offset
            x1_end, y1_end = cx - 10, cy - 10
            x2_start, y2_start = cx + offset, cy + offset
            x2_end, y2_end = cx + 10, cy + 10

        # 使用两个并行的 swipe 模拟双指手势
        self.device.shell(
            f"input swipe {x1_start} {y1_start} {x1_end} {y1_end} {duration} &"
            f" input swipe {x2_start} {y2_start} {x2_end} {y2_end} {duration}"
        )
        action = "放大" if scale > 1 else "缩小"
        return f"已在 ({cx}, {cy}) 执行{action}手势，比例 {scale}"

    def set_bluetooth(self, enable: bool) -> str:
        """
        开启或关闭蓝牙。

        参数:
            enable: True 开启，False 关闭
        返回:
            执行结果
        """
        action = "enable" if enable else "disable"
        result = self.device.shell(f"svc bluetooth {action}")
        state = "开启" if enable else "关闭"
        return result or f"已{state}蓝牙"

    def toggle_airplane_mode(self) -> str:
        """
        切换飞行模式。先读取当前状态，然后切换到相反状态。

        返回:
            执行结果
        """
        current = self.device.shell("settings get global airplane_mode_on").strip()
        new_state = "0" if current == "1" else "1"
        self.device.shell(f"settings put global airplane_mode_on {new_state}")
        # 广播状态变更
        self.device.shell(
            "am broadcast -a android.intent.action.AIRPLANE_MODE --ez state "
            + ("true" if new_state == "1" else "false")
        )
        state = "开启" if new_state == "1" else "关闭"
        return f"已{state}飞行模式"

    def list_files(self, remote_path: str) -> str:
        """
        列出设备上指定目录的内容。

        参数:
            remote_path: 设备上的目录路径
        返回:
            目录内容列表
        """
        result = self.device.shell(f"ls -la {remote_path}")
        if "No such file or directory" in result:
            return f"目录不存在: {remote_path}"
        return result

    def clear_logcat(self) -> str:
        """
        清除设备日志缓冲区。

        返回:
            执行结果
        """
        result = self.device.shell("logcat -c")
        return result or "已清除日志缓冲区"

    def get_clipboard(self) -> str:
        """
        获取设备剪贴板内容。

        返回:
            剪贴板文本内容
        """
        # 通过 am broadcast 获取剪贴板内容（需要 Android 10+）
        result = self.device.shell(
            "am broadcast -a clipper.get 2>/dev/null || "
            "service call clipboard 2 s16 com.android.shell 2>/dev/null"
        )
        if "result=" in result.lower():
            return result.strip()
        # 回退方案：通过 dumpsys 获取
        result = self.device.shell("dumpsys clipboard")
        return result.strip() or "无法获取剪贴板内容（可能需要 Clipper 应用或更高 Android 版本）"

    def set_clipboard(self, text: str) -> str:
        """
        设置设备剪贴板内容。

        参数:
            text: 要设置的文本
        返回:
            执行结果
        """
        escaped = text.replace("'", "'\\''")
        result = self.device.shell(
            f"am broadcast -a clipper.set -e text '{escaped}' 2>/dev/null || "
            f"service call clipboard 2 s16 com.android.shell i32 1 s16 '{escaped}' 2>/dev/null"
        )
        return result.strip() or f"已设置剪贴板内容: {text}"

    def set_screen_brightness(self, level: int) -> str:
        """
        设置屏幕亮度。

        参数:
            level: 亮度值 0-255
        返回:
            执行结果
        """
        level = max(0, min(255, level))
        # 先关闭自动亮度
        self.device.shell("settings put system screen_brightness_mode 0")
        self.device.shell(f"settings put system screen_brightness {level}")
        return f"已设置屏幕亮度为 {level}/255"

    def set_screen_orientation(self, orientation: str) -> str:
        """
        设置屏幕方向。

        参数:
            orientation: 方向值，支持 'auto'(自动旋转), 'portrait'(竖屏),
                        'landscape'(横屏), 'reverse_portrait'(反向竖屏),
                        'reverse_landscape'(反向横屏)
        返回:
            执行结果
        """
        orientation_map = {
            "auto": (-1, 1),        # user_rotation 无所谓, accelerometer_rotation=1
            "portrait": (0, 0),      # 0度, 关闭自动旋转
            "landscape": (1, 0),     # 90度
            "reverse_portrait": (2, 0),   # 180度
            "reverse_landscape": (3, 0),  # 270度
        }
        key = orientation.lower().strip()
        if key not in orientation_map:
            return f"不支持的方向: {orientation}。支持: auto, portrait, landscape, reverse_portrait, reverse_landscape"

        rotation, accel = orientation_map[key]
        self.device.shell(f"settings put system accelerometer_rotation {accel}")
        if rotation >= 0:
            self.device.shell(f"settings put system user_rotation {rotation}")
        return f"已设置屏幕方向为: {orientation}"
