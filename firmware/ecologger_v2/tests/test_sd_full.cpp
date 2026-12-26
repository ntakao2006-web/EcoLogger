// PC test of sd_logger.h when the SD card fills up (2026-11-07).
// The card is a small FAT32 image in memory with 512-byte clusters, so a 1 MiB file is 2048
// clusters, 6 files fit and the FAT is 99 sectors (big enough to see a whole-FAT scan).
// Built with g++ in WSL:
//   g++ -std=c++17 -O1 -o /tmp/test_sd_full tests/test_sd_full.cpp && /tmp/test_sd_full [image.bin [grown.bin]]
// The optional images are written for a second check with a standard FAT reader (test_sd_full_fat.py):
// a full card, and a card whose root directory grew into a second cluster.
#include <cassert>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <set>
#include <string>
#include <vector>

#define SD_LOGGER_TEST_CARD
static bool sdReady = true;
static std::string result;
static uint32_t fakeMs = 0;
static uint32_t millis() { return fakeMs; }

static std::vector<uint8_t> card;
static std::set<uint32_t> fatSectorsRead;
static uint32_t fatFirst = 0, fatLast = 0, dirFirst = 0, dirLast = 0, dirReads = 0;  // dirReads: reads in [dirFirst, dirLast)
static uint32_t fatReads = 0, failAt = 0, failCount = 0;  // the failAt-th FAT read (from 1) and the failCount-1 after it do not answer
static bool cardRead(uint32_t lba, uint8_t* b) {
  if ((lba + 1) * 512ULL > card.size()) return false;
  if (lba >= fatFirst && lba < fatLast) { fatReads++; if (failAt && fatReads >= failAt && fatReads < failAt + failCount) return false; }
  if (lba >= fatFirst && lba < fatLast) fatSectorsRead.insert(lba);
  if (lba >= dirFirst && lba < dirLast) dirReads++;
  memcpy(b, &card[lba * 512ULL], 512); return true;
}
static bool cardWrite(uint32_t lba, const uint8_t* b) {
  if ((lba + 1) * 512ULL > card.size()) return false;
  memcpy(&card[lba * 512ULL], b, 512); return true;
}
#include "../sd_logger.h"

// -DTEST_SPC=64 (32 KiB clusters like the real card) runs only the directory tests (SP-31); the others assume 512-byte clusters
#ifndef TEST_SPC
#define TEST_SPC 1
#endif
static const uint32_t PART = 2048, RES = 32, SPC = TEST_SPC, PER_FILE = 2048 / TEST_SPC, CL = 6 * PER_FILE + (TEST_SPC == 1 ? 300 : 45);  // 6 files fit next to a 40-cluster directory
static const uint32_t FATSZ = ((CL + 2) * 4 + 511) / 512;
static uint8_t* sec(uint32_t lba) { return &card[lba * 512ULL]; }
static uint32_t fatAt(uint32_t c) { return u32(sec(PART + RES) + c * 4) & 0x0fffffff; }
static uint32_t dataLba(uint32_t c) { return PART + RES + 2 * FATSZ + (c - 2) * SPC; }
static void setChain(uint32_t from, uint32_t n) {
  for (uint32_t f = 0; f < 2; f++) { uint8_t* fat = sec(PART + RES + f * FATSZ); for (uint32_t c = from; c < from + n; c++) p32(fat + c * 4, c == from + n - 1 ? 0x0fffffff : c + 1); }
  fatCached = 0xffffffff;
}

static void makeCard() {
  uint32_t partSize = RES + 2 * FATSZ + CL * SPC;
  card.assign((PART + partSize) * 512ULL, 0);
  fatFirst = PART + RES; fatLast = PART + RES + 2 * FATSZ;
  uint8_t* m = sec(0); m[446 + 4] = 0x0c; p32(m + 446 + 8, PART); p32(m + 446 + 12, partSize); m[510] = 0x55; m[511] = 0xaa;
  uint8_t* b = sec(PART);
  b[0] = 0xeb; b[1] = 0x58; b[2] = 0x90; memcpy(b + 3, "MSWIN4.1", 8);
  b[11] = 0; b[12] = 2; b[13] = SPC; b[14] = RES; b[16] = 2; b[21] = 0xf8; b[24] = 63; b[26] = 255;
  p32(b + 28, PART); p32(b + 32, partSize); p32(b + 36, FATSZ); p32(b + 44, 2); b[48] = 1; b[50] = 6;
  b[64] = 0x80; b[66] = 0x29; p32(b + 67, 0x12345678); memcpy(b + 71, "ECOLOGGER  ", 11); memcpy(b + 82, "FAT32   ", 8);
  b[510] = 0x55; b[511] = 0xaa;
  uint8_t* fs = sec(PART + 1); p32(fs, 0x41615252); p32(fs + 484, 0x61417272); p32(fs + 488, CL - 1); p32(fs + 492, 3); fs[510] = 0x55; fs[511] = 0xaa;
  memcpy(sec(PART + 6), b, 512); memcpy(sec(PART + 7), fs, 512);
  for (uint32_t f = 0; f < 2; f++) {
    uint8_t* fat = sec(PART + RES + f * FATSZ);
    p32(fat, 0x0ffffff8); p32(fat + 4, 0x0fffffff); p32(fat + 8, 0x0fffffff);
  }
  memcpy(sec(dataLba(2)), "ECOLOGGER  \x08", 12);  // volume label entry like a formatted card
  freeCursor = 2; fatCached = 0xffffffff; sdFull = false; sdLogging = false;
  assert(mountCard()); sdMounted = true;
}

// Writes one whole 1 MiB file: the first sector holds its index so it can be checked later.
static bool logOneFile() {
  if (!newSDLog()) return false;
  uint8_t mark[512] = {0}; snprintf((char*)mark, sizeof(mark), "file %lu", (unsigned long)logIndex);
  assert(partitionWrite(dataBase + (logFirst - 2) * clusterSectors, mark));
  logBytes = logCapacity; assert(logMetadata()); sdLogging = false; fakeMs += 105000;
  return true;
}

struct Entry { std::string name; uint32_t index, first, size; };
static std::vector<uint32_t> rootClusters() {
  std::vector<uint32_t> out; for (uint32_t c = 2; c >= 2 && c < CL + 2; c = fatAt(c)) { out.push_back(c); if (fatAt(c) >= 0x0ffffff8) break; }
  return out;
}
static std::vector<Entry> entries() {
  std::vector<Entry> out;
  for (uint32_t rc : rootClusters()) for (uint32_t s = 0; s < SPC; s++) for (uint32_t off = 0; off < 512; off += 32) {
    uint8_t* p = sec(dataLba(rc) + s) + off;
    if (p[0] == 0 || p[0] == 0xe5 || p[11] == 0x08) continue;
    out.push_back({std::string((char*)p, 11), (uint32_t)strtoul(std::string((char*)p + 2, 6).c_str(), nullptr, 10),
                   ((uint32_t)u16(p + 20) << 16) | u16(p + 26), u32(p + 28)});
  }
  return out;
}

// Every file's chain is one contiguous run, no cluster is shared, everything else is free,
// both FAT copies agree, and each file still holds its own first sector.
static void checkConsistent(unsigned expectFiles, uint32_t otherClusters = 0) {
  assert(!memcmp(sec(PART + RES), sec(PART + RES + FATSZ), FATSZ * 512));
  std::set<uint32_t> used; for (uint32_t rc : rootClusters()) used.insert(rc);
  unsigned el = 0;
  for (auto& e : entries()) {
    if (!e.first && !e.size && e.name.compare(0, 2, "EL") != 0) continue;  // an empty other file has no clusters
    uint32_t c = e.first, n = 0;
    while (true) { assert(c >= 3 && c < CL + 2); assert(used.insert(c).second); n++; uint32_t next = fatAt(c); if (next >= 0x0ffffff8) break; assert(next == c + 1); c = next; }
    if (e.name.compare(0, 2, "EL") == 0) {
      el++; assert(n == PER_FILE); assert(e.size == 1024 * 1024);
      char want[32]; snprintf(want, sizeof(want), "file %lu", (unsigned long)e.index);
      assert(!strcmp((char*)sec(dataLba(e.first)), want));
    } else assert(n == otherClusters);
  }
  assert(el == expectFiles);
  for (uint32_t c = 3; c < CL + 2; c++) if (!used.count(c)) assert(fatAt(c) == 0);
}

static void testFillsAndKeepsTheNewest() {
  makeCard();
  for (int i = 1; i <= 6; i++) assert(logOneFile());
  assert(!sdFull);
  checkConsistent(6);
  for (int i = 7; i <= 40; i++) assert(logOneFile());  // used to stop here: newSDLog() returned false
  assert(sdFull);
  checkConsistent(6);
  std::set<uint32_t> kept; for (auto& e : entries()) kept.insert(e.index);
  assert(kept == (std::set<uint32_t>{35, 36, 37, 38, 39, 40}));
  // Once full, a new file reuses the oldest file's run: it reads only the FAT sectors of the
  // removed and the new file (16 each here), not the whole FAT (99 sectors).
  fatSectorsRead.clear(); assert(logOneFile());
  printf("  FAT sectors read for a new file on a full card: %zu of %u\n", fatSectorsRead.size(), FATSZ);
  assert(fatSectorsRead.size() <= 2 * (PER_FILE / 128) + 2);
  puts("PASS: a full card drops the oldest EL files (34 of 40) and keeps the newest 6, FAT consistent");
}

static void testOtherFilesAreNeverRemoved() {
  makeCard();
  // A foreign file (e.g. copied by a PC) taking 3000 clusters right after the root directory.
  uint8_t* p = sec(dataLba(2)) + 32; memcpy(p, "VIDEO   TS ", 11); p[11] = 0x20; p[26] = 3; p32(p + 28, 3000 * SPC * 512);
  setChain(3, 3000);
  for (int i = 1; i <= 20; i++) assert(logOneFile());
  checkConsistent(4, 3000);
  bool video = false; for (auto& e : entries()) video |= e.name == "VIDEO   TS ";
  assert(video);
  puts("PASS: a non-EL file stays; only EL files are removed");
}

static void testNeverRemovesTheOnlyFile() {
  makeCard();
  // Foreign file filling all but one EL file's room: a second EL file never fits.
  uint8_t* p = sec(dataLba(2)) + 32; memcpy(p, "BIG     DAT", 11); p[11] = 0x20; p[26] = 3;
  setChain(3, CL - 1 - PER_FILE - 100);
  assert(logOneFile());
  assert(!newSDLog());  // the newest (only) file is not removed to make room
  assert(!sdFull && entries().size() == 2);  // BIG.DAT and the one EL file
  puts("PASS: the newest file is never removed (it gives up as before)");
}

// The root directory grows into a second cluster (2026-11-11). On the SUGO card (32 KiB clusters)
// this happened at file 1022: the cluster added to the directory was the first cluster of the
// run just reserved for the new file (not yet marked in the FAT), so the file's FAT chain also
// became the directory's, the file's data overwrote its own entry, and later entries were written
// inside that file. Here the 512-byte root cluster is filled with 15 other entries first, so the
// first EL file already needs a second directory cluster.
static void testRootDirectoryGrowsIntoItsOwnCluster() {
  makeCard();
  for (int i = 1; i < 16; i++) {  // slot 0 is the volume label
    uint8_t* p = sec(dataLba(2)) + i * 32; char n[12]; snprintf(n, sizeof(n), "OTHER%03dTXT", i);
    memcpy(p, n, 11); p[11] = 0x20;  // empty files: no clusters
  }
  for (int i = 1; i <= 4; i++) assert(logOneFile());
  std::vector<uint32_t> root = rootClusters();
  assert(root.size() == 2);  // the label + 15 files, then one more cluster for the EL entries
  std::set<uint32_t> dir(root.begin(), root.end());
  unsigned el = 0;
  for (auto& e : entries()) {
    if (e.name.compare(0, 2, "EL") != 0) continue;
    el++;
    for (uint32_t c = e.first, n = 0; n < PER_FILE; n++, c++) assert(!dir.count(c));  // no shared cluster
    assert(fatAt(e.first + PER_FILE - 1) >= 0x0ffffff8);
    char want[32]; snprintf(want, sizeof(want), "file %lu", (unsigned long)e.index);
    assert(!strcmp((char*)sec(dataLba(e.first)), want));  // the file still holds its own data
  }
  assert(el == 4);
  // Full card from here: the oldest are removed and the second directory cluster stays a directory.
  for (int i = 5; i <= 20; i++) assert(logOneFile());
  assert(rootClusters() == root);
  std::set<uint32_t> kept; for (auto& e : entries()) if (e.name.compare(0, 2, "EL") == 0) kept.insert(e.index);
  assert(kept == (std::set<uint32_t>{15, 16, 17, 18, 19, 20}));
  for (auto& e : entries()) if (e.name.compare(0, 2, "EL") == 0)
    for (uint32_t c = e.first, n = 0; n < PER_FILE; n++, c++) assert(!dir.count(c));
  puts("PASS: the root directory grows into its own cluster, never into a new file's run");
}

// SP-25 (2026-12-09): the entry gets FAT dates in Japan time from the NAV-PVT: none until the time is known, then modified each
// second and created once. The day, month and year roll over at 15:00 UTC.
static void pvt(int y, int mo, int d, int h, int mi, int s, uint8_t valid = 7) {
  uint8_t p[92] = {0}; p[4] = y; p[5] = y >> 8; p[6] = mo; p[7] = d; p[8] = h; p[9] = mi; p[10] = s; p[11] = valid; fatClock(p);
}
static std::string fatText(uint16_t date, uint16_t time) {
  char t[32]; snprintf(t, sizeof(t), "%04d-%02d-%02d %02d:%02d:%02d", 1980 + (date >> 9), (date >> 5) & 15, date & 31, time >> 11, (time >> 5) & 63, (time & 31) * 2);
  return t;
}
static void testFatDates() {
  makeCard(); fatDate = fatTime = 0;
  assert(newSDLog()); logBytes = 512; assert(logMetadata());
  uint8_t* e = sec(dirSector) + dirOffset;
  for (int i = 14; i < 26; i++) if (i != 20 && i != 21) assert(e[i] == 0);  // no time yet: no dates (as before)
  pvt(2026, 12, 8, 23, 54, 17, 3);  // date and time valid but not fully resolved: not used
  assert(!fatDate);
  pvt(2026, 12, 8, 23, 54, 17); assert(logMetadata());
  assert(fatText(u16(e + 16), u16(e + 14)) == "2026-12-09 08:54:16");  // created (2 s steps)
  assert(fatText(u16(e + 24), u16(e + 22)) == "2026-12-09 08:54:16" && u16(e + 18) == u16(e + 16));
  pvt(2026, 12, 8, 23, 55, 1); assert(logMetadata());
  assert(fatText(u16(e + 16), u16(e + 14)) == "2026-12-09 08:54:16");  // created stays
  assert(fatText(u16(e + 24), u16(e + 22)) == "2026-12-09 08:55:00");  // modified moves on
  assert(u32(e + 28) == 512 && !memcmp(e, "EL000001BIN", 11));
  struct { int y, mo, d, h, mi, s; const char* want; } cases[] = {
      {2026, 4, 30, 14, 59, 59, "2026-04-30 23:59:58"}, {2026, 4, 30, 15, 0, 0, "2026-05-01 00:00:00"},
      {2026, 12, 31, 15, 0, 0, "2027-01-01 00:00:00"}, {2028, 2, 28, 15, 0, 0, "2028-02-29 00:00:00"},
      {2028, 2, 29, 16, 30, 10, "2028-03-01 01:30:10"}, {2027, 2, 28, 15, 0, 0, "2027-03-01 00:00:00"},
      {2026, 1, 31, 20, 0, 0, "2026-02-01 05:00:00"}};
  for (auto& c : cases) { pvt(c.y, c.mo, c.d, c.h, c.mi, c.s); assert(fatText(fatDate, fatTime) == c.want); }
  sdLogging = false; fatDate = fatTime = 0;
  puts("PASS: FAT dates in Japan time from the NAV-PVT (created once, modified each second, day/month/year roll over)");
}

// SP-31 (2026-12-10): a new file must not read the whole root directory. The 3,046-file card had 3 directory clusters and
// took 0.6-0.8 s per file; a full 32 GB card (29,808 files) has ~30 and would outlast the SD queue. Here the directory is
// 40 clusters of 512 bytes (other files' entries), and EL files are made until the card is long full.
static uint32_t newFileDirReads() { dirReads = 0; assert(newSDLog()); uint32_t n = dirReads;
  uint8_t mark[512] = {0}; snprintf((char*)mark, sizeof(mark), "file %lu", (unsigned long)logIndex);
  assert(partitionWrite(dataBase + (logFirst - 2) * clusterSectors, mark));
  logBytes = logCapacity; assert(logMetadata()); sdLogging = false; fakeMs += 105000; return n; }
static const uint32_t DIR = 40, SLOTS = 16 * SPC, PART_READ = 2 * SPC + 1;  // a part: 2 clusters and the new entry's sector
// A card whose root directory is DIR clusters (2..DIR+1), all but the last full of other (empty) files; `holes` are left free.
static void longDirectoryCard(std::set<uint32_t> holes = {}) {
  makeCard(); setChain(2, DIR);
  for (uint32_t c = 2; c < 2 + DIR - 1; c++) for (uint32_t i = 0; i < SLOTS; i++) {
    if ((c == 2 && i == 0) || holes.count(c * SLOTS + i)) continue;  // the volume label, the holes
    uint8_t* p = sec(dataLba(c) + i / 16) + i % 16 * 32; char n[12]; snprintf(n, sizeof(n), "O%07uTXT", (unsigned)(c * SLOTS + i));
    memcpy(p, n, 11); p[11] = 0x20;
  }
  freeCursor = 2 + DIR; assert(mountCard());
  dirFirst = dataLba(2); dirLast = dataLba(2 + DIR);
}
static std::set<uint32_t> keptFiles() { std::set<uint32_t> k; for (auto& e : entries()) if (e.name.compare(0, 2, "EL") == 0) k.insert(e.index); return k; }
static std::set<uint32_t> range(uint32_t a, uint32_t b) { std::set<uint32_t> k; for (uint32_t i = a; i <= b; i++) k.insert(i); return k; }
static void testNewFileReadsOnlyPartOfALongDirectory() {
  longDirectoryCard();
  uint32_t first = newFileDirReads();  // after mount: all of it, as before
  printf("  directory sectors read: first file after mount %u of %u\n", first, DIR * SPC);
  assert(first == DIR * SPC + 1);  // and the sector the new entry goes in, read again to write it
  uint32_t most = 0, full = 0;
  for (int i = 2; i <= 60; i++) { uint32_t n = newFileDirReads(); if (n > PART_READ) full++; else if (n > most) most = n; checkConsistent(i < 6 ? i : 6); }
  printf("  files 2-60: whole directory read %u times, otherwise at most %u sectors\n", full, most);
  assert(full == 0 && most <= PART_READ);  // the card filled with the oldest in the part read
  assert(sdFull && rootClusters().size() == DIR);
  assert(keptFiles() == range(55, 60));
  // The oldest file is not where it is expected (it never is without a Linux write, which forgets the place): all is read
  // again, the real oldest goes, and the card stays consistent.
  for (uint32_t c = 2; c < 2 + DIR; c++) for (uint32_t i = 0; i < SLOTS; i++) {
    uint8_t* p = sec(dataLba(c) + i / 16) + i % 16 * 32;
    if (!memcmp(p, "EL000055BIN", 11)) { uint32_t f = ((uint32_t)u16(p + 20) << 16) | u16(p + 26); p[0] = 0xe5;
      for (uint32_t k = 0; k < PER_FILE; k++) for (uint32_t t = 0; t < 2; t++) p32(sec(PART + RES + t * FATSZ) + (f + k) * 4, 0); fatCached = 0xffffffff; }
  }
  assert(newFileDirReads() > DIR * SPC);
  // A full card drops the oldest first (as before): the real oldest, 56, goes, not a file found in the part read
  assert(keptFiles() == range(57, 61));
  checkConsistent(5);
  assert(newFileDirReads() <= PART_READ);
  // Mounting again (and a Linux write, W) forgets the places: the next file reads all of it once.
  assert(mountCard()); assert(newFileDirReads() > DIR * SPC); assert(newFileDirReads() <= PART_READ);
  checkConsistent(5);
  dirFirst = dirLast = 0;
  puts("PASS: a new file reads at most 2 of 40 directory clusters (all of it after mount and when the oldest is not where it was)");
}
// Free slots in the middle of the directory (files deleted on a PC). A whole read puts the new entry in the first free slot,
// so files land in the holes; when such a file is the oldest, it is not in the part read from the previous oldest's place
// and all of it is read again. On this card (6 files) that is the holes + 1 whole reads every 7 files; on the real card
// (29,808 files) about the holes + 1 per 29,808 files. Never more than before (every file read all of it). The oldest
// always goes first and the card stays consistent.
static void testHolesInTheDirectory() {
  longDirectoryCard({2 * SLOTS + 5, 20 * SLOTS + 3});
  uint32_t full = 0, total = 0;
  for (uint32_t i = 1; i <= 60; i++) {
    uint32_t n = newFileDirReads(); total++;
    assert(n <= PART_READ || n > DIR * SPC);  // a part or all of it, nothing in between
    if (n > PART_READ) full++;
    checkConsistent(i < 6 ? i : 6);
    assert(keptFiles() == range(i < 6 ? 1 : i - 5, i));
  }
  printf("  holes: whole directory read %u of %u times\n", full, total);
  assert(full <= 3 + (total - 6) * 3 / 7 + 1);  // mount and 2 holes before the card filled, then 3 every 7 files
  dirFirst = dirLast = 0;
  puts("PASS: with free slots in the middle of the directory the oldest always goes first and reads settle to 2 clusters");
}

// SP-31: the first file after mount (power-on) looks for room from just after the newest file, not from cluster 2 (that read
// the FAT of every file on the card first). The card is mounted again as at power-on (freeCursor back to 2).
static void testFirstFileAfterMountLooksAfterTheNewest() {
  makeCard();
  for (int i = 1; i <= 5; i++) assert(logOneFile());
  freeCursor = 2; assert(mountCard());
  fatSectorsRead.clear(); assert(logOneFile());
  printf("  FAT sectors read for the first file after mount with 5 files on the card: %zu (the files' FAT is %u)\n", fatSectorsRead.size(), 5 * PER_FILE * 4 / 512);
  assert(fatSectorsRead.size() <= PER_FILE * 4 / 512 + 2);  // the new file's FAT, not the 5 files before it
  checkConsistent(6);
  puts("PASS: the first file after mount looks for room after the newest file");
}

// 2026-12-26: a FAT sector that could not be read (fatGet's 0xffffffff) was taken for the end of the directory's chain. With no
// free slot up to there, the link to the rest was overwritten by a new cluster: every later file left the listing. With one, the
// newest files were not seen and their numbers were used again. Here each FAT read of a new file fails in turn, once and twice.
struct Listing { std::vector<uint32_t> root; std::vector<std::string> names; };
static Listing listing() { Listing l{rootClusters(), {}}; for (auto& e : entries()) l.names.push_back(e.name); return l; }
static void testFatReadErrors(const char* what, void (*prepare)(), bool full) {
  prepare(); std::vector<uint8_t> image = card;
  struct { uint32_t cursor, from, min, index; bool known, full; } was{freeCursor, dirFrom, dirMin, logIndex, dirKnown, sdFull};
  auto restore = [&] { card = image; freeCursor = was.cursor; dirFrom = was.from; dirMin = was.min; logIndex = was.index; dirKnown = was.known; sdFull = was.full;
                       sdLogging = false; fatCached = 0xffffffff; fatReads = failAt = 0; };
  const Listing before = listing(); const std::vector<Entry> old = entries();
  std::string oldest; for (auto& e : old) if (e.name.compare(0, 2, "EL") == 0 && (oldest.empty() || e.name < oldest)) oldest = e.name;
  fatReads = 0; assert(newSDLog()); const uint32_t reads = fatReads, made = logIndex;
  unsigned cut = 0, lost = 0, twice = 0, bad = 0, stopped[3] = {0, 0, 0};
  for (uint32_t n = 1; n <= 2; n++) for (uint32_t at = 1; at <= reads; at++) {
    if (reads > 400 && at > 100 && at + 100 < reads && at % 101) continue;  // 512-byte clusters: freeing a file is 2,048 times the same two reads
    restore(); failAt = at; failCount = n;
    bool ok = newSDLog(); failAt = 0;
    if (!ok) stopped[n]++;
    Listing after = listing();
    bool isCut = after.root.size() < before.root.size() || !std::equal(before.root.begin(), before.root.end(), after.root.begin());
    std::multiset<std::string> names(after.names.begin(), after.names.end());
    unsigned gone = 0, again = 0; for (auto& x : before.names) if (!names.count(x) && !(full && x == oldest)) gone++;
    for (auto& x : names) if (names.count(x) > 1) again++;
    cut += isCut; lost += gone > 0; twice += again > 0;
    // No cluster belongs to two files or to a file and the directory (clusters nobody owns are allowed: space, not data)
    std::vector<char> used(CL + 2); bool cross = false; for (uint32_t c : after.root) used[c] = 1;
    for (auto& e : entries()) for (uint32_t c = e.first; c >= 2 && c < CL + 2; c = fatAt(c)) { if (used[c]) { cross = true; break; } used[c] = 1; }
    bad += cross || memcmp(sec(PART + RES), sec(PART + RES + FATSZ), FATSZ * 512) || (ok && logIndex != made);
    if (isCut || gone || again || cross) continue;
    // sdWorker tries once more when the first file after power-on could not be made: it is made, with the number it should have had
    if (!ok) { assert(newSDLog()); assert(logIndex == made); assert(std::equal(before.root.begin(), before.root.end(), rootClusters().begin())); }
    // Power off and on: the next file is made, with the next number
    sdLogging = false; sdFull = false; freeCursor = 2; assert(mountCard()); assert(newSDLog()); assert(logIndex == made + 1);
  }
  printf("  %s: %u FAT reads; directory cut %u, files lost from the listing %u, a number used twice %u, other damage %u; SD logging stopped by one failure at %u places, by two in a row at %u\n",
         what, reads, cut, lost, twice, bad, stopped[1], stopped[2]);
  if (cut || lost || twice || bad) { fflush(stdout); assert(!"a FAT read error damaged the listing"); }
  restore(); sdFull = false;
}
static void powerOn() { freeCursor = 2; sdFull = false; assert(mountCard()); }
// A directory of 3 clusters whose links are in different FAT sectors, as on a card in use: the first two are full of other (empty)
// files, the EL files are in the last. `fill` takes the free slots left there, `hole` frees one in the first cluster.
static void cardWithFiles(int files, bool fill, bool hole = false) {
  makeCard(); const uint32_t dir[3] = {2, 130, SPC == 1 ? 260 : CL + 1};
  for (uint32_t f = 0; f < 2; f++) for (int i = 0; i < 3; i++) p32(sec(PART + RES + f * FATSZ) + dir[i] * 4, i < 2 ? dir[i + 1] : 0x0fffffff);
  auto others = [&](uint32_t c) { for (uint32_t i = 0; i < SLOTS; i++) { uint8_t* p = sec(dataLba(c) + i / 16) + i % 16 * 32;
    if (p[0]) continue; char n[12]; snprintf(n, sizeof(n), "O%07uTXT", (unsigned)(c * SLOTS + i)); memcpy(p, n, 11); p[11] = 0x20; } };
  others(dir[0]); others(dir[1]); freeCursor = 2; assert(mountCard());
  for (int i = 0; i < files; i++) assert(logOneFile());
  if (fill) others(dir[2]);
  if (hole) sec(dataLba(2))[64] = 0xe5;
}
static void testFatReadErrorsNeverHideFiles() {
  testFatReadErrors("power-on, room at the end of the directory", [] { cardWithFiles(3, false); powerOn(); }, false);
  testFatReadErrors("power-on, a free slot near the start", [] { cardWithFiles(3, false, true); powerOn(); }, false);
  testFatReadErrors("power-on, the directory is full and grows", [] { cardWithFiles(3, true); powerOn(); }, false);
  testFatReadErrors("recording, next file", [] { cardWithFiles(3, false); }, false);
  testFatReadErrors("recording, the directory is full and grows", [] { cardWithFiles(3, true); }, false);
  testFatReadErrors("power-on, the card is full", [] { cardWithFiles(9, false); powerOn(); }, true);
  testFatReadErrors("recording, the card is full", [] { cardWithFiles(9, false); }, true);
  puts("PASS: a FAT sector that cannot be read never hides files, reuses a number or mixes clusters");
}

// FILES (the listing sent to Linux) said "that is all" when the chain could not be read
static void testListingSaysWhenItCouldNotReadAll() {
  cardWithFiles(3, false);
  sdFiles(); assert(result.find("\"index\":3,") != std::string::npos && result.back() == ']');
  fatCached = 0xffffffff; fatReads = 0; failAt = 1; failCount = 2; sdFiles(); failAt = 0;
  assert(result == "SD_READ_ERROR");
  puts("PASS: FILES answers SD_READ_ERROR, not a short list, when the directory chain cannot be read");
}

int main(int argc, char** argv) {
  static uint8_t sectors[3][512];  // allocateBuffers() in logger_impl.h gives these on the board (FW-3, 案-FW-A5)
  fatBuf = sectors[0]; sectorBuf = sectors[1]; logBuf = sectors[2];
  testNewFileReadsOnlyPartOfALongDirectory();
  testHolesInTheDirectory();
  testFatReadErrorsNeverHideFiles();
  testListingSaysWhenItCouldNotReadAll();
  if (TEST_SPC != 1) return 0;
  testFirstFileAfterMountLooksAfterTheNewest();
  testFillsAndKeepsTheNewest();
  testOtherFilesAreNeverRemoved();
  testNeverRemovesTheOnlyFile();
  testRootDirectoryGrowsIntoItsOwnCluster();
  std::vector<uint8_t> grown = card;  // two directory clusters, EL000015-EL000020 and 15 other files
  testFatDates();  // after taking `grown` (from 12/9 it ran first and grown.bin was its one-file card)
  if (argc > 1) {  // the card after filling, for the standard FAT reader
    makeCard(); for (int i = 1; i <= 15; i++) assert(logOneFile());
    FILE* f = fopen(argv[1], "wb"); fwrite(card.data(), 1, card.size(), f); fclose(f);
  }
  if (argc > 2) { FILE* f = fopen(argv[2], "wb"); fwrite(grown.data(), 1, grown.size(), f); fclose(f); }
  return 0;
}
