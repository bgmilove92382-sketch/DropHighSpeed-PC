import os
import socket
import struct
import subprocess
import threading
import time
from tkinter import filedialog, messagebox
import customtkinter as ctk
import qrcode

TCP_PORT = 8888
UDP_PORT = 9999
BUFFER_SIZE = 131072
SAVE_DIR = os.path.join(os.path.expanduser("~"), "Downloads", "DropHighSpeed")
os.makedirs(SAVE_DIR, exist_ok=True)

ctk.set_appearance_mode("dark")
ctk.set_default_color_theme("blue")


def ensure_firewall_rules():
    try:
        cmd = (
            'netsh advfirewall firewall show rule name="DropHighSpeed" >nul 2>&1 || '
            '(netsh advfirewall firewall add rule name="DropHighSpeed" dir=in action=allow protocol=TCP localport=8888 && '
            'netsh advfirewall firewall add rule name="DropHighSpeedUDP" dir=in action=allow protocol=UDP localport=9999)'
        )
        subprocess.Popen(cmd, shell=True)
    except Exception:
        pass


def get_local_ip():
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"


def get_device_name():
    return f"{socket.gethostname()} (PC)"


def get_unique_path(directory, filename):
    base, ext = os.path.splitext(filename)
    candidate = os.path.join(directory, filename)
    counter = 1
    while os.path.exists(candidate):
        candidate = os.path.join(directory, f"{base}_{counter}{ext}")
        counter += 1
    return candidate


def write_java_utf(sock_file, text):
    encoded = text.encode("utf-8")
    sock_file.write(struct.pack(">H", len(encoded)))
    sock_file.write(encoded)


def read_java_utf(sock_file):
    raw_len = sock_file.read(2)
    if len(raw_len) < 2:
        return ""
    length = struct.unpack(">H", raw_len)[0]
    return sock_file.read(length).decode("utf-8", errors="replace")


class DropHighSpeedPC(ctk.CTk):
    def __init__(self):
        super().__init__()
        self.title("Drop High Speed — PC Edition")
        self.geometry("760x560")
        self.configure(fg_color="#05080F")

        self.running = True
        self.selected_files = []
        self.target_ip = None
        self.target_name = None

        ensure_firewall_rules()
        self.build_ui()
        threading.Thread(target=self.start_receiver_server, daemon=True).start()
        threading.Thread(target=self.start_udp_beacon, daemon=True).start()
        threading.Thread(target=self.start_udp_listener, daemon=True).start()

    def build_ui(self):
        header = ctk.CTkFrame(self, fg_color="#0044CC", corner_radius=0, height=64)
        header.pack(fill="x")
        ctk.CTkLabel(
            header,
            text="⚡ Drop High Speed — PC Edition",
            font=("Segoe UI", 20, "bold"),
            text_color="#FFFFFF",
        ).pack(side="left", padx=20, pady=16)

        self.lbl_net_badge = ctk.CTkLabel(
            header,
            text=f"📡 {get_device_name()} • Ready",
            font=("Segoe UI", 12, "bold"),
            text_color="#00E5FF",
            fg_color="#0A192F",
            corner_radius=12,
            padx=12,
            pady=5,
        )
        self.lbl_net_badge.pack(side="right", padx=20)

        body = ctk.CTkFrame(self, fg_color="transparent")
        body.pack(fill="both", expand=True, padx=20, pady=18)
        body.grid_columnconfigure(0, weight=1)
        body.grid_columnconfigure(1, weight=1)
        body.grid_rowconfigure(0, weight=1)

        left_card = ctk.CTkFrame(body, fg_color="#11161F", corner_radius=18, border_width=1, border_color="#1E293B")
        left_card.grid(row=0, column=0, sticky="nsew", padx=(0, 10))

        ctk.CTkLabel(left_card, text="⬇ Receive on PC", font=("Segoe UI", 18, "bold"), text_color="#FFFFFF").pack(pady=(16, 4))
        ctk.CTkLabel(left_card, text="Scan QR on Mobile or tap PC in Radar", font=("Segoe UI", 12), text_color="#94A3B8").pack()

        self.qr_label = ctk.CTkLabel(left_card, text="")
        self.qr_label.pack(pady=14)
        self.refresh_qr()

        self.lbl_recv_status = ctk.CTkLabel(left_card, text="Waiting for mobile sender...", font=("Segoe UI", 13, "bold"), text_color="#00E5FF")
        self.lbl_recv_status.pack(pady=(4, 6))

        self.prog_recv = ctk.CTkProgressBar(left_card, width=280, progress_color="#00E5FF")
        self.prog_recv.set(0)
        self.prog_recv.pack(pady=4)

        self.lbl_recv_speed = ctk.CTkLabel(left_card, text="Saved to: Downloads\\DropHighSpeed", font=("Segoe UI", 11), text_color="#94A3B8")
        self.lbl_recv_speed.pack(pady=(4, 12))

        ctk.CTkButton(
            left_card,
            text="📂 Open Downloads Folder",
            fg_color="#0E2942",
            border_width=1,
            border_color="#00E5FF",
            text_color="#00E5FF",
            hover_color="#163B5C",
            command=lambda: os.startfile(SAVE_DIR),
        ).pack(pady=(0, 14))

        right_card = ctk.CTkFrame(body, fg_color="#11161F", corner_radius=18, border_width=1, border_color="#1E293B")
        right_card.grid(row=0, column=1, sticky="nsew", padx=(10, 0))

        ctk.CTkLabel(right_card, text="➤ Send to Mobile", font=("Segoe UI", 18, "bold"), text_color="#FFFFFF").pack(pady=(16, 4))
        ctk.CTkLabel(right_card, text="Open RECEIVE on Mobile first", font=("Segoe UI", 12), text_color="#94A3B8").pack()

        self.lbl_selected_files = ctk.CTkLabel(right_card, text="0 file(s) selected", font=("Segoe UI", 13, "bold"), text_color="#00E5FF")
        self.lbl_selected_files.pack(pady=(14, 8))

        btn_row = ctk.CTkFrame(right_card, fg_color="transparent")
        btn_row.pack(pady=4)

        ctk.CTkButton(
            btn_row,
            text="➕ Select Files",
            width=135,
            height=38,
            fg_color="#0066FF",
            hover_color="#0052CC",
            font=("Segoe UI", 13, "bold"),
            command=self.pick_files,
        ).pack(side="left", padx=5)

        ctk.CTkButton(
            btn_row,
            text="📁 Select Folder",
            width=135,
            height=38,
            fg_color="#0E2942",
            border_width=1,
            border_color="#00E5FF",
            text_color="#00E5FF",
            font=("Segoe UI", 13, "bold"),
            command=self.pick_folder,
        ).pack(side="left", padx=5)

        radar_box = ctk.CTkFrame(right_card, fg_color="#0A101D", corner_radius=12)
        radar_box.pack(fill="x", padx=16, pady=14)

        self.lbl_radar = ctk.CTkLabel(radar_box, text="🔍 Scanning for Mobile Receiver...", font=("Segoe UI", 12), text_color="#94A3B8")
        self.lbl_radar.pack(pady=(8, 4))

        self.btn_send_to_mobile = ctk.CTkButton(
            radar_box,
            text="SEND TO MOBILE",
            height=42,
            fg_color="#00B4FF",
            text_color="#000000",
            font=("Segoe UI", 13, "bold"),
            state="disabled",
            command=self.trigger_send,
        )
        self.btn_send_to_mobile.pack(fill="x", padx=12, pady=(4, 10))

        self.lbl_send_status = ctk.CTkLabel(right_card, text="Ready to transfer", font=("Segoe UI", 12, "bold"), text_color="#FFFFFF")
        self.lbl_send_status.pack(pady=(6, 4))

        self.prog_send = ctk.CTkProgressBar(right_card, width=280, progress_color="#00E5FF")
        self.prog_send.set(0)
        self.prog_send.pack(pady=4)

        self.lbl_send_speed = ctk.CTkLabel(right_card, text="0.00 MB/s", font=("Segoe UI", 13, "bold"), text_color="#00E5FF")
        self.lbl_send_speed.pack(pady=(4, 12))

    def refresh_qr(self):
        ip = get_local_ip()
        payload = f"DROPHS://{ip}:{TCP_PORT}"
        qr_img = qrcode.make(payload).resize((185, 185))
        ctk_img = ctk.CTkImage(light_image=qr_img, dark_image=qr_img, size=(185, 185))
        self.qr_label.configure(image=ctk_img)
        self.after(5000, self.refresh_qr)

    def pick_files(self):
        paths = filedialog.askopenfilenames(title="Select Files to Send to Mobile")
        if paths:
            self.selected_files.extend(paths)
            self.lbl_selected_files.configure(text=f"{len(self.selected_files)} file(s) ready")

    def pick_folder(self):
        folder = filedialog.askdirectory(title="Select Folder to Send to Mobile")
        if folder:
            count = 0
            for root, _, files in os.walk(folder):
                for f in files:
                    self.selected_files.append(os.path.join(root, f))
                    count += 1
            self.lbl_selected_files.configure(text=f"{len(self.selected_files)} file(s) ready (+{count} from folder)")

    def start_udp_beacon(self):
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        name = get_device_name()
        while self.running:
            try:
                ip = get_local_ip()
                if ip != "127.0.0.1":
                    msg = f"DROPHS|{name}|{ip}|⚡ PC Wi-Fi / LAN".encode("utf-8")
                    sock.sendto(msg, ("255.255.255.255", UDP_PORT))
            except Exception:
                pass
            time.sleep(1.0)

    def start_udp_listener(self):
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind(("", UDP_PORT))
        sock.settimeout(1.2)
        my_ip = get_local_ip()
        while self.running:
            try:
                data, addr = sock.recvfrom(512)
                sender_ip = addr[0]
                if sender_ip == my_ip:
                    continue
                msg = data.decode("utf-8", errors="ignore")
                if msg.startswith("DROPHS|"):
                    parts = msg.split("|")
                    if len(parts) >= 2:
                        dev_name = parts[1]
                        self.target_ip = sender_ip
                        self.target_name = dev_name
                        self.after(0, lambda n=dev_name: self.on_mobile_found(n))
            except Exception:
                pass

    def on_mobile_found(self, name):
        self.lbl_radar.configure(text=f"✅ Found Mobile: {name}", text_color="#00E5FF")
        self.btn_send_to_mobile.configure(text=f"➤ SEND TO {name.upper()}", state="normal")

    def trigger_send(self):
        if not self.selected_files:
            messagebox.showwarning("No Files", "Select files or a folder first!")
            return
        if not self.target_ip:
            messagebox.showwarning("No Device", "Open RECEIVE on your mobile first!")
            return
        files_to_send = list(self.selected_files)
        self.selected_files.clear()
        self.lbl_selected_files.configure(text="Sending batch...")
        threading.Thread(target=self.send_worker, args=(self.target_ip, files_to_send), daemon=True).start()

    def send_worker(self, target_ip, file_paths):
        sock = None
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            sock.settimeout(7.0)
            sock.connect((target_ip, TCP_PORT))
            sock.settimeout(None)

            out_stream = sock.makefile("wb", buffering=BUFFER_SIZE)
            in_stream = sock.makefile("rb")

            total = len(file_paths)
            out_stream.write(struct.pack(">I", total))

            for idx, path in enumerate(file_paths, start=1):
                fname = os.path.basename(path)
                fsize = os.path.getsize(path)
                write_java_utf(out_stream, fname)
                out_stream.write(struct.pack(">Q", fsize))

                sent = 0
                start_t = time.time()
                last_ui = start_t
                with open(path, "rb") as f:
                    while True:
                        chunk = f.read(BUFFER_SIZE)
                        if not chunk:
                            break
                        out_stream.write(chunk)
                        sent += len(chunk)
                        now = time.time()
                        if now - last_ui >= 0.15 or sent == fsize:
                            elapsed = max(now - start_t, 0.05)
                            mbps = (sent / (1024 * 1024)) / elapsed
                            pct = (sent / fsize) if fsize > 0 else 1.0
                            self.after(0, lambda fn=fname, i=idx, t=total, p=pct, s=mbps: self.update_send_ui(fn, i, t, p, s))
                            last_ui = now
                out_stream.flush()

            sock.settimeout(5.0)
            try:
                in_stream.read(1)
            except Exception:
                pass

            self.after(0, lambda t=total: self.finish_send_ui(t))
        except Exception as e:
            self.after(0, lambda err=str(e): self.lbl_send_status.configure(text=f"❌ Failed: {err}"))
        finally:
            if sock:
                try:
                    sock.close()
                except Exception:
                    pass

    def update_send_ui(self, fname, idx, total, pct, mbps):
        self.lbl_send_status.configure(text=f"[{idx}/{total}] {fname}")
        self.prog_send.set(pct)
        self.lbl_send_speed.configure(text=f"{mbps:.2f} MB/s • {int(pct * 100)}%")

    def finish_send_ui(self, total):
        self.prog_send.set(1.0)
        self.lbl_send_status.configure(text=f"✅ Sent {total} file(s) to Mobile!")
        self.lbl_selected_files.configure(text="0 file(s) selected • Ready for more")

    def start_receiver_server(self):
        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        srv.bind(("0.0.0.0", TCP_PORT))
        srv.listen(5)

        while self.running:
            try:
                client, _ = srv.accept()
                client.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                in_stream = client.makefile("rb", buffering=BUFFER_SIZE)
                out_stream = client.makefile("wb")

                raw_total = in_stream.read(4)
                if len(raw_total) < 4:
                    client.close()
                    continue
                total_files = struct.unpack(">I", raw_total)[0]

                for idx in range(1, total_files + 1):
                    fname = read_java_utf(in_stream)
                    raw_size = in_stream.read(8)
                    fsize = struct.unpack(">Q", raw_size)[0]

                    out_path = get_unique_path(SAVE_DIR, fname)
                    received = 0
                    start_t = time.time()
                    last_ui = start_t

                    with open(out_path, "wb") as f:
                        while received < fsize:
                            to_read = min(BUFFER_SIZE, fsize - received)
                            chunk = in_stream.read(to_read)
                            if not chunk:
                                break
                            f.write(chunk)
                            received += len(chunk)
                            now = time.time()
                            if now - last_ui >= 0.15 or received == fsize:
                                elapsed = max(now - start_t, 0.05)
                                mbps = (received / (1024 * 1024)) / elapsed
                                pct = (received / fsize) if fsize > 0 else 1.0
                                self.after(0, lambda fn=fname, i=idx, t=total_files, p=pct, s=mbps: self.update_recv_ui(fn, i, t, p, s))
                                last_ui = now

                out_stream.write(b"\x01")
                out_stream.flush()
                time.sleep(0.2)
                client.close()
                self.after(0, lambda t=total_files: self.finish_recv_ui(t))
            except Exception:
                pass

    def update_recv_ui(self, fname, idx, total, pct, mbps):
        self.lbl_recv_status.configure(text=f"Receiving [{idx}/{total}]: {fname}")
        self.prog_recv.set(pct)
        self.lbl_recv_speed.configure(text=f"{mbps:.2f} MB/s • {int(pct * 100)}%")

    def finish_recv_ui(self, total):
        self.prog_recv.set(1.0)
        self.lbl_recv_status.configure(text=f"✅ Received {total} file(s)!")
        self.lbl_recv_speed.configure(text="Saved in: Downloads\\DropHighSpeed")


if __name__ == "__main__":
    app = DropHighSpeedPC()
    app.mainloop()
