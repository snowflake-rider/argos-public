// ESP32-C3 SuperMini + LD2451 -> BLE -> Raspberry Pi
// (DHT11, CDS 는 STM32 로 옮김 : STM32 -> LoRa(RYLR896) -> 파이 -> iot_server -> DB)
// PlatformIO 용 (라이브러리는 platformio.ini 의 lib_deps 로 자동 설치)
// Canonical source: src/main.cpp; keep this Arduino IDE sketch in sync.
// 배선: LD2451 TX -> GPIO4(ESP32 RX), RX -> GPIO5(ESP32 TX), VCC 5V, GND
//
// BLE   : T,순번,타깃수,경보[,각도,거리,방향,속도,SNR]...\n  (LD2451 프레임마다, 최대 RADAR_MAX_HZ)
//         N,순번\n  (LD2451 데이터가 RADAR_TIMEOUT 동안 없을 때 1초마다 -> 파이가 "레이더 없음" 표시)
//         방향 1=접근, 0=멀어짐 / 각도 도(-는 왼쪽) / 거리 m / 속도 km/h
// 기록  : 타깃이 있는 LD2451 프레임을 플래시(LittleFS) /log/ 에 저장 (PC/파이 없이 밖에서 시험할 때 확인용)
//         최대 0.8MB 유지, 넘으면 가장 오래된 기록부터 약 100KB 씩 지움
//         한 줄 = 부팅번호,부팅후ms,타깃수,경보,각도,거리,방향,속도,SNR  (타깃마다 한 줄)
//         시리얼(115200)로 명령 : dump(내용 출력)  clear(지우기)  info(크기)
//         PC 에서 받기 : python tools/radar_log.py COM5   (CSV 저장 + 경고 단계 요약)
#include <Arduino.h>
#include <NimBLEDevice.h>
#include <LittleFS.h>

#if !CONFIG_IDF_TARGET_ESP32C3
#error "Build for ESP32-C3; the previous ESP32-S3 boards are retired."
#endif
#define RADAR_RX 4
#define RADAR_TX 5
#define RADAR_BAUD 115200
#define RADAR_MAX_HZ 10			// BLE 로 보내는 최대 횟수/초 (그 사이에 온 프레임은 마지막 것만 보냄)
#define RADAR_TIMEOUT 5000		// ms, 이 시간 동안 LD2451 프레임이 없으면 N 전송
#define RADAR_MAX_TARGET 10
#define RADAR_SIM 0				// 1 이면 LD2451 없이 가짜 차량(60m -> 3m 접근)을 만들어서 전송 (테스트용)

// 부팅 시 LD2451 에 쓰는 감지 설정 (설정은 레이더에 저장됨). 감지 방향/타깃 없음 지연은 레이더의 현재 값 유지
#define RADAR_MAX_DIST 100		// m, 최대 감지 거리 (10~255)
#define RADAR_MIN_SPEED 2		// km/h, 이보다 느린 물체는 무시 (0~120)

#define LOG_DIR "/log"
#define OLD_LOG_FILE "/radar.csv"	// 예전 한 파일 기록 (있으면 첫 조각으로 옮김)
#define BOOT_FILE "/boot.txt"
#define LOG_MAX_BYTES (800 * 1024)	// 기록 최대 0.8MB. 넘으면 가장 오래된 기록부터 지움
#define LOG_MAX_SEGS 8				// 조각 파일 수 (한 번에 지우는 양 = 0.8MB / 8 = 약 100KB)
#define LOG_SEG_BYTES (LOG_MAX_BYTES / LOG_MAX_SEGS - 256)	// 조각 하나 크기 (마지막 줄이 넘쳐도 최대를 안 넘게 여유)

#ifndef BLE_NAME
#define BLE_NAME "pi2304_radar"
#endif
#define NUS_SERVICE "6e400001-b5a3-f393-e0a9-e50e24dcca9e"
#define NUS_RX      "6e400002-b5a3-f393-e0a9-e50e24dcca9e"	// 파이 -> ESP32 (지금은 사용 안 함)
#define NUS_TX      "6e400003-b5a3-f393-e0a9-e50e24dcca9e"	// ESP32 -> 파이

NimBLECharacteristic* txChr;
volatile bool bleConnected = false;

struct RadarTarget
{
	int8_t angle;		// 도
	uint8_t dist;		// m
	uint8_t dir;		// 1=접근, 0=멀어짐
	uint8_t speed;		// km/h
	uint8_t snr;
};
struct RadarFrame
{
	uint8_t count;
	uint8_t alarm;
	RadarTarget t[RADAR_MAX_TARGET];
};
RadarFrame radar;
bool radarPending = false;		// 아직 BLE 로 안 보낸 새 프레임이 있음
unsigned long lastRadarFrame = 0, lastRadarSend = 0, lastNoRadar = 0;
uint32_t radarSeq = 0;
uint32_t radarBytes = 0, radarFrames = 0;	// 진단용 : LD2451 에서 받은 바이트/완성 프레임 수

File logFile;
uint32_t logFirstSeg = 0, logLastSeg = 0;	// 남아 있는 조각 번호 범위 (0 = 없음)
uint32_t logTotalBytes = 0;
uint32_t bootNo = 0;

// ---------------- BLE ----------------

class ServerCB : public NimBLEServerCallbacks
{
	void onConnect(NimBLEServer* s, NimBLEConnInfo& info) override
	{
		bleConnected = true;
		Serial.printf("BLE connected : %s\n", info.getAddress().toString().c_str());
	}
	void onDisconnect(NimBLEServer* s, NimBLEConnInfo& info, int reason) override
	{
		bleConnected = false;
		Serial.printf("BLE disconnected (reason=%d), advertising again\n", reason);
	}
};

void setupBle()
{
	NimBLEDevice::init(BLE_NAME);
	NimBLEDevice::setMTU(247);	// 타깃 10개(약 130바이트)도 한 패킷에 들어가도록

	NimBLEServer* srv = NimBLEDevice::createServer();
	srv->setCallbacks(new ServerCB());
	srv->advertiseOnDisconnect(true);

	NimBLEService* svc = srv->createService(NUS_SERVICE);
	txChr = svc->createCharacteristic(NUS_TX, NIMBLE_PROPERTY::NOTIFY);
	svc->createCharacteristic(NUS_RX, NIMBLE_PROPERTY::WRITE | NIMBLE_PROPERTY::WRITE_NR);
	// Register the service and characteristics before starting the GATT server.
	svc->start();
	srv->start();

	NimBLEAdvertising* adv = NimBLEDevice::getAdvertising();
	adv->setName(BLE_NAME);	// Pi production receiver selects the registered address.
	adv->start();
}

void bleSend(const char* buf, int len)
{
	if(bleConnected)
		txChr->notify((const uint8_t*)buf, len);
}

// ---------------- 감지 기록 (LittleFS) ----------------
// /log/00000001.csv, 00000002.csv ... 조각 파일에 나눠 기록. 조각이 LOG_SEG_BYTES 가 되면 다음 조각으로 넘어가고,
// 조각이 LOG_MAX_SEGS 개를 넘으면 가장 오래된 조각부터 지움 -> 전체는 항상 LOG_MAX_BYTES(0.8MB) 이하, 최근 기록 유지

void logSegPath(char* buf, uint32_t no)
{
	sprintf(buf, LOG_DIR "/%08lu.csv", (unsigned long)no);
}

// 조각 번호 범위(가장 오래된 것 ~ 가장 새 것)와 전체 크기
void scanLogSegs()
{
	logFirstSeg = 0;
	logLastSeg = 0;
	logTotalBytes = 0;
	File dir = LittleFS.open(LOG_DIR);
	for(File f = dir.openNextFile(); f; f = dir.openNextFile())
	{
		uint32_t no = strtoul(f.name(), nullptr, 10);
		if(no)
		{
			if(!logFirstSeg || no < logFirstSeg)
				logFirstSeg = no;
			if(no > logLastSeg)
				logLastSeg = no;
			logTotalBytes += f.size();
		}
		f.close();
	}
	dir.close();
}

// 오래된 조각을 지워서 조각 수를 maxSegs 이하로
void trimLogSegs(uint32_t maxSegs)
{
	char path[32];
	while(logFirstSeg && logLastSeg - logFirstSeg + 1 > maxSegs)
	{
		logSegPath(path, logFirstSeg);
		File f = LittleFS.open(path, "r");
		if(f)
		{
			logTotalBytes -= f.size();
			f.close();
			LittleFS.remove(path);
		}
		logFirstSeg++;
	}
}

// 새 조각 열기 (새 조각 자리를 위해 오래된 조각 정리)
void openNewLogSeg()
{
	char path[32];
	if(logFile)
		logFile.close();
	logLastSeg++;
	if(!logFirstSeg)
		logFirstSeg = logLastSeg;
	trimLogSegs(LOG_MAX_SEGS);
	logSegPath(path, logLastSeg);
	logFile = LittleFS.open(path, "a");
}

void setupLog()
{
	if(!LittleFS.begin(true))		// 처음이면 포맷
	{
		Serial.println("LOG : LittleFS 마운트 실패, 기록 안 함");
		return;
	}

	// 부팅 번호 : 밖에서 전원을 껐다 켠 구간을 나눠 보기 위해 (시계가 없어서 시간은 부팅 후 ms 로 기록)
	File f;
	if(LittleFS.exists(BOOT_FILE) && (f = LittleFS.open(BOOT_FILE, "r")))
	{
		bootNo = f.parseInt();
		f.close();
	}
	bootNo++;
	f = LittleFS.open(BOOT_FILE, "w");
	if(f)
	{
		f.print(bootNo);
		f.close();
	}

	LittleFS.mkdir(LOG_DIR);		// 이미 있으면 아무 일 없음
	scanLogSegs();

	// 예전 방식의 한 파일 기록(/radar.csv)이 있으면 첫 조각으로 옮김
	if(LittleFS.exists(OLD_LOG_FILE) && !logLastSeg)
	{
		char path[32];
		logSegPath(path, 1);
		LittleFS.rename(OLD_LOG_FILE, path);
		scanLogSegs();
	}

	// 마지막 조각에 이어서 기록 (가득 찼으면 새 조각)
	if(logLastSeg)
	{
		char path[32];
		logSegPath(path, logLastSeg);
		logFile = LittleFS.open(path, "a");
		if(logFile && logFile.size() >= LOG_SEG_BYTES)
			openNewLogSeg();
	}
	else
	{
		openNewLogSeg();
	}
	Serial.printf("LOG : 부팅 #%lu, 기록 %lu bytes / 최대 %u bytes (조각 %lu~%lu)\n", (unsigned long)bootNo,
		(unsigned long)logTotalBytes, LOG_MAX_BYTES, (unsigned long)logFirstSeg, (unsigned long)logLastSeg);
}

// 타깃이 있는 프레임만 기록. 전원을 갑자기 빼도 남도록 매번 flush
void logRadarFrame()
{
	if(!logFile || radar.count == 0)
		return;
	size_t before = logFile.size();
	for(uint8_t i = 0; i < radar.count; i++)
	{
		RadarTarget& t = radar.t[i];
		logFile.printf("%lu,%lu,%u,%u,%d,%u,%u,%u,%u\n", (unsigned long)bootNo, millis(),
			radar.count, radar.alarm, t.angle, t.dist, t.dir, t.speed, t.snr);
	}
	logFile.flush();
	logTotalBytes += logFile.size() - before;
	if(logFile.size() >= LOG_SEG_BYTES)
		openNewLogSeg();
}

// Restart only the LD2451, without erasing its settings or ESP32 logs.
void restartRadar();

// 시리얼 명령 : dump / clear / info / radar-restart
void handleSerialCommand()
{
	static char cmd[16];
	static uint8_t n = 0;
	while(Serial.available())
	{
		char c = Serial.read();
		if(c != '\n' && c != '\r')
		{
			if(n < sizeof(cmd) - 1)
				cmd[n++] = c;
			continue;
		}
		if(n == 0)
			continue;
		cmd[n] = 0;
		n = 0;

		if(!strcmp(cmd, "dump"))
		{
			// 오래된 조각부터 순서대로 출력
			if(logFile)
				logFile.flush();
			Serial.printf("=== RADAR LOG BEGIN boot=%lu ms=%lu size=%lu ===\n", (unsigned long)bootNo, millis(),
				(unsigned long)logTotalBytes);
			char path[32];
			uint8_t buf[256];
			for(uint32_t no = logFirstSeg; no && no <= logLastSeg; no++)
			{
				logSegPath(path, no);
				File f = LittleFS.open(path, "r");
				while(f && f.available())
				{
					int len = f.read(buf, sizeof(buf));
					Serial.write(buf, len);
				}
				if(f)
					f.close();
			}
			Serial.println("=== RADAR LOG END ===");
		}
		else if(!strcmp(cmd, "clear"))
		{
			if(logFile)
				logFile.close();
			trimLogSegs(0);
			logFirstSeg = logLastSeg = 0;
			logTotalBytes = 0;
			openNewLogSeg();
			Serial.println("=== RADAR LOG CLEARED ===");
		}
		else if(!strcmp(cmd, "radar-restart"))
		{
			restartRadar();
		}
		else if(!strcmp(cmd, "info"))
		{
			Serial.printf("LOG : 부팅 #%lu, 기록 %lu bytes / 최대 %u bytes (조각 %lu~%lu), 남은 공간 %u bytes\n",
				(unsigned long)bootNo, (unsigned long)logTotalBytes, LOG_MAX_BYTES, (unsigned long)logFirstSeg,
				(unsigned long)logLastSeg, LittleFS.totalBytes() - LittleFS.usedBytes());
			Serial.printf("RADAR : 받은 바이트 %lu, 프레임 %lu, 마지막 프레임 %.1f초 전\n", (unsigned long)radarBytes,
				(unsigned long)radarFrames, radarFrames ? (millis() - lastRadarFrame) / 1000.0 : -1.0);
		}
		else
		{
			Serial.printf("알 수 없는 명령 '%s' (dump / clear / info / radar-restart)\n", cmd);
		}
	}
}

// ---------------- LD2451 ----------------

// 프레임 : F4 F3 F2 F1 | 길이(2, 리틀엔디안) | 타깃수, 경보, [각도+0x80, 거리, 방향, 속도, SNR] x 타깃수 | F8 F7 F6 F5
// 타깃이 없으면 길이 0 인 프레임이 올 수 있음
void parseRadarByte(uint8_t b)
{
	radarBytes++;
	static const uint8_t HEAD[4] = {0xF4, 0xF3, 0xF2, 0xF1};
	static const uint8_t TAIL[4] = {0xF8, 0xF7, 0xF6, 0xF5};
	static uint8_t buf[2 + RADAR_MAX_TARGET * 5];
	static uint8_t state = 0;		// 0~3 헤더, 4~5 길이, 6 데이터, 7 꼬리
	static uint16_t len = 0, idx = 0;

	switch(state)
	{
		case 0: case 1: case 2: case 3:
			if(b == HEAD[state])
				state++;
			else
				state = (b == HEAD[0]) ? 1 : 0;
			return;
		case 4:
			len = b;
			state = 5;
			return;
		case 5:
			len |= b << 8;
			idx = 0;
			if(len > sizeof(buf))
				state = 0;		// 비정상 길이 -> 버리고 헤더부터 다시
			else
				state = len ? 6 : 7;
			return;
		case 6:
			buf[idx++] = b;
			if(idx >= len)
			{
				idx = 0;
				state = 7;
			}
			return;
		case 7:
			if(b != TAIL[idx])
			{
				state = (b == HEAD[0]) ? 1 : 0;
				return;
			}
			if(++idx < 4)
				return;
			state = 0;

			// 전체 보고서를 확인한 뒤에만 마지막 정상 프레임을 교체한다.
			RadarFrame frame = {};
			if(len)
			{
				if(len < 2 || buf[0] > RADAR_MAX_TARGET || len != 2 + 5 * buf[0])
					return;
				frame.count = buf[0];
				frame.alarm = buf[1];
				for(uint8_t i = 0; i < frame.count; i++)
				{
					const uint8_t* p = buf + 2 + i * 5;
					if(p[2] > 1)
						return;
					frame.t[i] = {static_cast<int8_t>(p[0] - 0x80), p[1], p[2], p[3], p[4]};
				}
			}
			radar = frame;
			logRadarFrame();
			radarPending = true;
			lastRadarFrame = millis();
			radarFrames++;
			return;
	}
}

#if RADAR_SIM
// 30km/h 로 60m 에서 3m 까지 다가오는 차 1대, 그다음 2초 동안 타깃 없음, 반복
void simRadar()
{
	static unsigned long last = 0, start = 0;
	unsigned long now = millis();
	if(now - last < 100)
		return;
	last = now;

	float dist = 60 - (now - start) / 1000.0 * (30 / 3.6);
	if(dist < -20)		// 3m 도착 후 약 2초 쉼
		start = now;

	if(dist >= 3)
	{
		radar.count = 1;
		radar.alarm = dist < 20;
		radar.t[0] = {(int8_t)-5, (uint8_t)dist, 1, 30, 120};
	}
	else
	{
		radar.count = 0;
		radar.alarm = 0;
	}
	logRadarFrame();
	radarPending = true;
	lastRadarFrame = now;
}
#endif

// 설정 명령 : FD FC FB FA | 길이(2) | 명령(2) + 값 | 04 03 02 01
// ACK      : FD FC FB FA | 길이(2) | 명령|0x0100(2) + 상태(2, 0=성공) + 값 | 04 03 02 01
// ACK 를 기다리는 동안 들어오는 데이터 프레임(F4..)은 버림. 성공하면 상태 뒤의 값을 resp 에 복사
bool radarCommand(uint16_t cmd, const uint8_t* val, uint8_t valLen, uint8_t* resp = nullptr, uint8_t respLen = 0)
{
	static const uint8_t HEAD[4] = {0xFD, 0xFC, 0xFB, 0xFA};
	static const uint8_t TAIL[4] = {0x04, 0x03, 0x02, 0x01};
	uint8_t len = 2 + valLen;

	Serial1.write(HEAD, 4);
	Serial1.write(len);
	Serial1.write((uint8_t)0);
	Serial1.write(cmd & 0xFF);
	Serial1.write(cmd >> 8);
	if(valLen)
		Serial1.write(val, valLen);
	Serial1.write(TAIL, 4);

	uint8_t buf[32];
	uint8_t state = 0;		// 0~3 헤더, 4~5 길이, 6 데이터
	uint16_t ackLen = 0, idx = 0;
	unsigned long start = millis();
	while(millis() - start < 500)
	{
		if(!Serial1.available())
		{
			delay(1);
			continue;
		}
		uint8_t b = Serial1.read();
		if(state < 4)
		{
			state = (b == HEAD[state]) ? state + 1 : (b == HEAD[0]);
			continue;
		}
		if(state == 4)
		{
			ackLen = b;
			state = 5;
			continue;
		}
		if(state == 5)
		{
			ackLen |= b << 8;
			idx = 0;
			state = (ackLen >= 4 && ackLen <= sizeof(buf)) ? 6 : 0;
			continue;
		}
		buf[idx++] = b;
		if(idx < ackLen)
			continue;

		// buf : 명령(2) 상태(2) 값...
		state = 0;
		if((buf[0] | buf[1] << 8) != (cmd | 0x0100))
			continue;		// 다른 명령의 ACK
		if(buf[2] != 0 || buf[3] != 0)
			return false;
		for(uint8_t i = 0; i < respLen && 4 + i < ackLen; i++)
			resp[i] = buf[4 + i];
		return true;
	}
	return false;
}

// 레이더 펌웨어 버전 확인 + 감지 설정(최대 거리, 최소 속도) 적용
void setupRadar()
{
	static const uint8_t enable[2] = {0x01, 0x00};
	bool ok = false;
	for(int i = 0; i < 3 && !ok; i++)		// 부팅 직후엔 응답이 늦을 수 있어서 몇 번 시도
	{
		delay(i * 300);
		ok = radarCommand(0x00FF, enable, 2);
	}
	if(!ok)
	{
		Serial.println("LD2451 : 응답 없음 (배선 TX->GPIO4, RX->GPIO5, 5V 확인)");
		return;
	}

	// 버전 : 종류(2, 0x2451) + 메인 버전(2) + 서브 버전(4)
	uint8_t ver[8];
	if(radarCommand(0x00A0, nullptr, 0, ver, sizeof(ver)))
		Serial.printf("LD2451 : 연결 OK, 펌웨어 V%u.%02u.%02x%02x%02x%02x (type %02X%02X)\n",
			ver[3], ver[2], ver[7], ver[6], ver[5], ver[4], ver[1], ver[0]);

	// 감지 설정 : 최대 거리(m), 방향(0=멀어짐만 1=접근만 2=모두), 최소 속도(km/h), 타깃 없음 지연(s)
	uint8_t p[4];
	if(radarCommand(0x0012, nullptr, 0, p, sizeof(p)))
	{
		Serial.printf("LD2451 : 현재 설정 최대 %um, 방향 %u, 최소 %ukm/h, 지연 %us\n", p[0], p[1], p[2], p[3]);
		if(p[0] != RADAR_MAX_DIST || p[2] != RADAR_MIN_SPEED)
		{
			p[0] = RADAR_MAX_DIST;
			p[2] = RADAR_MIN_SPEED;
			if(radarCommand(0x0002, p, 4) && radarCommand(0x0012, nullptr, 0, p, sizeof(p)))
				Serial.printf("LD2451 : 변경 완료  최대 %um, 방향 %u, 최소 %ukm/h, 지연 %us\n", p[0], p[1], p[2], p[3]);
			else
				Serial.println("LD2451 : 설정 변경 실패");
		}
	}
	else
	{
		Serial.println("LD2451 : 설정 읽기 실패");
	}

	if(!radarCommand(0x00FE, nullptr, 0))		// 설정 종료 -> 다시 데이터 출력
		Serial.println("LD2451 : 설정 종료 응답 없음 (데이터가 안 나오면 레이더 전원을 껐다 켤 것)");
}

void restartRadar()
{
	const uint8_t enable[2] = {0x01, 0x00};
	if(!radarCommand(0x00FF, enable, sizeof(enable)))
	{
		Serial.println("LD2451 restart: configuration enable failed");
		return;
	}
	if(!radarCommand(0x00A3, nullptr, 0))
	{
		Serial.println("LD2451 restart: no acknowledgement");
		radarCommand(0x00FE, nullptr, 0);
		return;
	}
	Serial.println("LD2451 restart: acknowledged; waiting for real UART frames");
}

void sendRadar()
{
	unsigned long now = millis();

	if(now - lastRadarFrame >= RADAR_TIMEOUT)
		radarPending = false;
	if(radarPending && now - lastRadarSend >= 1000 / RADAR_MAX_HZ)
	{
		radarPending = false;
		lastRadarSend = now;

		char buf[32 + RADAR_MAX_TARGET * 24];
		int len = snprintf(buf, sizeof(buf), "T,%lu,%u,%u", (unsigned long)radarSeq++, radar.count, radar.alarm);
		for(uint8_t i = 0; i < radar.count; i++)
		{
			RadarTarget& t = radar.t[i];
			len += snprintf(buf + len, sizeof(buf) - len, ",%d,%u,%u,%u,%u", t.angle, t.dist, t.dir, t.speed, t.snr);
		}
		buf[len++] = '\n';
		bleSend(buf, len);
	}

	// LD2451 이 안 붙어 있거나 끊겼을 때 파이가 알 수 있도록
	if(now - lastRadarFrame >= RADAR_TIMEOUT && now - lastNoRadar >= 1000)
	{
		lastNoRadar = now;
		char buf[24];
		int len = snprintf(buf, sizeof(buf), "N,%lu\n", (unsigned long)radarSeq++);
		bleSend(buf, len);
	}
}

// ---------------- main ----------------

void setup()
{
	Serial.begin(115200);

	// BLE/플래시 기록 중에 loop 가 잠깐 멈춰도 레이더 데이터가 넘치지 않도록 버퍼를 크게
	Serial1.setRxBufferSize(4096);
	Serial1.begin(RADAR_BAUD, SERIAL_8N1, RADAR_RX, RADAR_TX);
	delay(1000);		// USB 시리얼 연결 + 레이더 부팅 대기
	setupLog();
#if !RADAR_SIM
	setupRadar();
#endif

	setupBle();
	Serial.printf("BLE advertising as %s\n", BLE_NAME);
	Serial.printf("BLE address: %s\n", NimBLEDevice::getAddress().toString().c_str());
	Serial.printf("Board: ESP32-C3 SuperMini; radar RX=%d TX=%d baud=%d\n", RADAR_RX, RADAR_TX, RADAR_BAUD);
}

void loop()
{
	handleSerialCommand();

	while(Serial1.available())
	{
		parseRadarByte(Serial1.read());
	}
#if RADAR_SIM
	simRadar();
#endif
	sendRadar();

	delay(1);	// idle 태스크와 BLE 태스크에 CPU 양보
}
