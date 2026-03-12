import os
import sys

import yaml
from mcp.server.fastmcp import FastMCP, Image

from .adbdevicemanager import AdbDeviceManager

# 全局变量，在 main() 中初始化
mcp = FastMCP("android")
deviceManager: AdbDeviceManager = None  # type: ignore


def _load_config() -> tuple[dict, str | None]:
    """
    从当前工作目录或用户 home 目录加载配置文件。

    返回:
        (配置字典, 设备名称或None)
    """
    config_name = "config.yaml"
    # 优先从当前工作目录查找，其次从用户 home 目录查找
    search_paths = [
        os.path.join(os.getcwd(), config_name),
        os.path.join(os.path.expanduser("~"), ".android-adb", config_name),
    ]

    config_path = None
    for path in search_paths:
        if os.path.exists(path):
            config_path = path
            break

    device_name = None
    config = {}

    if config_path:
        try:
            with open(config_path, encoding="utf-8") as f:
                config = yaml.safe_load(f.read()) or {}
            device_config = config.get("device", {})
            configured_name = device_config.get("name") if device_config else None
            if configured_name and configured_name.strip():
                device_name = configured_name.strip()
                print(f"已从 {config_path} 加载配置")
                print(f"配置的设备: {device_name}")
            else:
                print(f"已从 {config_path} 加载配置")
                print("配置中未指定设备，如果只有一个设备连接将自动选择")
        except Exception as e:
            print(f"加载配置文件 {config_path} 出错: {e}", file=sys.stderr)
            sys.exit(1)
    else:
        print(f"未找到配置文件 {config_name}，将使用自动选择设备模式")

    return config, device_name


# ========== MCP 工具注册 ==========

@mcp.tool()
def get_packages() -> str:
    """获取设备上所有已安装的应用包名"""
    return deviceManager.get_packages()

@mcp.tool()
def execute_adb_shell_command(command: str) -> str:
    """执行 ADB shell 命令并返回输出"""
    return deviceManager.execute_adb_shell_command(command)

@mcp.tool()
def get_uilayout() -> str:
    """获取当前界面中可点击元素的信息"""
    return deviceManager.get_uilayout()

@mcp.tool()
def get_screenshot() -> Image:
    """截取设备屏幕截图并返回"""
    compressed_path = deviceManager.take_screenshot()
    return Image(path=compressed_path)

@mcp.tool()
def get_screenshot_ocr(search_string: str, confidence_threshold: float = 60.0) -> list[dict]:
    """在截图中搜索指定文本并返回其位置坐标"""
    return deviceManager.ocr_on_screenshot(search_string, confidence_threshold)

@mcp.tool()
def get_screenshot_text(confidence_threshold: float = 30.0) -> list[dict]:
    """使用 OCR 获取截图中的所有文本及坐标"""
    return deviceManager.ocr_on_screenshot(search_string=None, confidence_threshold=confidence_threshold)

@mcp.tool()
def get_package_action_intents(package_name: str) -> list[str]:
    """获取指定包的 Activity Resolver Table 中所有非数据 Action"""
    return deviceManager.get_package_action_intents(package_name)

@mcp.tool()
def tap(x: int, y: int) -> str:
    """点击屏幕指定坐标"""
    return deviceManager.tap(x, y)

@mcp.tool()
def swipe(x1: int, y1: int, x2: int, y2: int, duration: int = 300) -> str:
    """从一个坐标滑动到另一个坐标，duration 为毫秒"""
    return deviceManager.swipe(x1, y1, x2, y2, duration)

@mcp.tool()
def input_text(text: str) -> str:
    """在当前焦点输入框中输入文本"""
    return deviceManager.input_text(text)

@mcp.tool()
def press_key(keycode: str) -> str:
    """发送按键事件，支持 KEYCODE_HOME/BACK/ENTER 等或简写 HOME/BACK 或数字键码"""
    return deviceManager.press_key(keycode)

@mcp.tool()
def launch_app(package_name: str) -> str:
    """启动指定应用"""
    return deviceManager.launch_app(package_name)

@mcp.tool()
def stop_app(package_name: str) -> str:
    """强制停止指定应用"""
    return deviceManager.stop_app(package_name)

@mcp.tool()
def get_current_activity() -> str:
    """获取当前前台 Activity 的包名和类名"""
    return deviceManager.get_current_activity()

@mcp.tool()
def get_device_info() -> dict:
    """获取设备基础信息，包括型号、品牌、系统版本、分辨率等"""
    return deviceManager.get_device_info()

@mcp.tool()
def push_file(local_path: str, remote_path: str) -> str:
    """推送本地文件到设备"""
    return deviceManager.push_file(local_path, remote_path)

@mcp.tool()
def pull_file(remote_path: str, local_path: str) -> str:
    """从设备拉取文件到本地"""
    return deviceManager.pull_file(remote_path, local_path)

@mcp.tool()
def install_apk(apk_path: str) -> str:
    """安装 APK 到设备"""
    return deviceManager.install_apk(apk_path)

@mcp.tool()
def uninstall_app(package_name: str) -> str:
    """卸载指定应用"""
    return deviceManager.uninstall_app(package_name)

@mcp.tool()
def get_battery_info() -> dict:
    """获取设备电池信息，包括电量、充电状态、温度等"""
    return deviceManager.get_battery_info()

@mcp.tool()
def record_screen(duration: int = 10) -> str:
    """录制设备屏幕，duration 为秒数，最大 180"""
    return deviceManager.record_screen(duration)

@mcp.tool()
def get_logcat(filter_expr: str = "", lines: int = 100) -> str:
    """获取设备日志"""
    return deviceManager.get_logcat(filter_expr, lines)

@mcp.tool()
def set_wifi(enable: bool) -> str:
    """开启或关闭 WiFi"""
    return deviceManager.set_wifi(enable)

@mcp.tool()
def long_press(x: int, y: int, duration: int = 1000) -> str:
    """长按屏幕指定坐标，duration 为毫秒"""
    return deviceManager.long_press(x, y, duration)

@mcp.tool()
def wait_for_element(text: str, timeout: int = 10) -> dict:
    """等待指定文本的元素出现在界面上"""
    return deviceManager.wait_for_element(text, timeout)


@mcp.tool()
def list_devices() -> list[dict]:
    """列出所有已连接的 Android 设备及其状态信息"""
    return AdbDeviceManager.list_devices()

@mcp.tool()
def clear_app_data(package_name: str) -> str:
    """清除指定应用的所有数据（等同于在设置中清除数据）"""
    return deviceManager.clear_app_data(package_name)

@mcp.tool()
def start_activity(package_name: str, activity_name: str, extras: str = "") -> str:
    """启动指定的 Activity，extras 为额外参数如 '-e key value --ei intKey 1'"""
    return deviceManager.start_activity(package_name, activity_name, extras)

@mcp.tool()
def open_url(url: str) -> str:
    """通过 am start 在设备上打开指定 URL"""
    return deviceManager.open_url(url)

@mcp.tool()
def grant_permission(package_name: str, permission: str) -> str:
    """授予应用运行时权限，如 android.permission.CAMERA"""
    return deviceManager.grant_permission(package_name, permission)

@mcp.tool()
def revoke_permission(package_name: str, permission: str) -> str:
    """撤销应用运行时权限，如 android.permission.CAMERA"""
    return deviceManager.revoke_permission(package_name, permission)

@mcp.tool()
def double_tap(x: int, y: int, interval: int = 100) -> str:
    """双击屏幕指定坐标，interval 为两次点击间隔毫秒数"""
    return deviceManager.double_tap(x, y, interval)

@mcp.tool()
def pinch_zoom(cx: int, cy: int, scale: float = 2.0, duration: int = 500) -> str:
    """在指定中心点执行缩放手势，scale>1 放大，scale<1 缩小"""
    return deviceManager.pinch_zoom(cx, cy, scale, duration)

@mcp.tool()
def set_bluetooth(enable: bool) -> str:
    """开启或关闭蓝牙"""
    return deviceManager.set_bluetooth(enable)

@mcp.tool()
def toggle_airplane_mode() -> str:
    """切换飞行模式（自动检测当前状态并切换到相反状态）"""
    return deviceManager.toggle_airplane_mode()

@mcp.tool()
def list_files(remote_path: str) -> str:
    """列出设备上指定目录的文件和文件夹"""
    return deviceManager.list_files(remote_path)

@mcp.tool()
def clear_logcat() -> str:
    """清除设备日志缓冲区"""
    return deviceManager.clear_logcat()

@mcp.tool()
def get_clipboard() -> str:
    """获取设备剪贴板内容"""
    return deviceManager.get_clipboard()

@mcp.tool()
def set_clipboard(text: str) -> str:
    """设置设备剪贴板内容"""
    return deviceManager.set_clipboard(text)

@mcp.tool()
def set_screen_brightness(level: int) -> str:
    """设置屏幕亮度，level 范围 0-255，会自动关闭自动亮度"""
    return deviceManager.set_screen_brightness(level)

@mcp.tool()
def set_screen_orientation(orientation: str) -> str:
    """设置屏幕方向，支持 auto/portrait/landscape/reverse_portrait/reverse_landscape"""
    return deviceManager.set_screen_orientation(orientation)


def main():
    """MCP 服务器入口函数"""
    global deviceManager
    _, device_name = _load_config()
    deviceManager = AdbDeviceManager(device_name)
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
