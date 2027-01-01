/* SPDX-License-Identifier: GPL-3.0-only */
#include "storage_block.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>
/* Declared by the next work order; provided here so this test file compiles
 * and exercises the contract before production code lands. */
int kshim_gpt_find_linux_boot(const struct kshim_blockdev *, struct kshim_partition *, void *, size_t);
static unsigned char disk[4096u * 1024u], scratch[8192];
static unsigned reads, writes;
static int read_error;
static struct kshim_blockdev dev;
static void le32(unsigned char *p, uint32_t n) { for(unsigned i=0;i<4;i++) p[i]=(unsigned char)(n>>(8*i)); }
static void le64(unsigned char *p, uint64_t n) { for(unsigned i=0;i<8;i++) p[i]=(unsigned char)(n>>(8*i)); }
/* Independent MSB-first polynomial division with explicit reflected input. */
static uint32_t fixture_crc(const unsigned char *p, size_t n) {
    uint32_t crc=~0u;
    while(n--) { unsigned char b=*p++; for(unsigned i=0;i<8;i++) {
        unsigned bit=((crc>>31) ^ (b>>i)) & 1u;
        crc<<=1; if(bit) crc^=0x04c11db7u;
    }}
    uint32_t out=0; for(unsigned i=0;i<32;i++) out|=((crc>>i)&1u)<<(31-i);
    return ~out;
}
static int rd(void *ctx,uint64_t lba,uint32_t n,void *p) {
    (void)ctx; reads++; if(read_error) return -1;
    assert(lba+n<=dev.block_count); memcpy(p,disk+lba*dev.block_size,(size_t)n*dev.block_size); return 0;
}
static int wr(void *ctx,uint64_t lba,uint32_t n,const void *p) {
    (void)ctx; writes++; assert(lba+n<=dev.block_count);
    memcpy(disk+lba*dev.block_size,p,(size_t)n*dev.block_size); return 0;
}
static int fl(void *ctx) { (void)ctx; return 0; }
static unsigned char *entry(unsigned n) { return disk+2*dev.block_size+n*128; }
static void entry_name(unsigned char *e,const char *s) {
    memset(e+56,0,72); for(unsigned i=0;s[i];i++) e[56+2*i]=(unsigned char)s[i];
}
static void reseal(void) {
    unsigned char *h=disk+dev.block_size;
    le32(h+88,fixture_crc(entry(0),512)); le32(h+16,0); le32(h+16,fixture_crc(h,92));
}
static void fixture(unsigned block_size) {
    static const unsigned char uuid_gpt[16]={0x51,0x4a,0xe3,0xb0,0x12,0x64,0xec,0x45,0xb0,0x45,0xbe,0xf3,0x66,0x4d,0x14,0xd3};
    memset(disk,0,sizeof(disk)); dev=(struct kshim_blockdev){0,block_size,1024,rd,wr,fl};
    unsigned char *h=disk+block_size;
    memcpy(h,"EFI PART",8); le32(h+8,0x00010000); le32(h+12,92);
    le64(h+24,1); le64(h+32,1023); le64(h+40,34); le64(h+48,990); h[56]=1;
    le64(h+72,2); le32(h+80,4); le32(h+84,128);
    entry(0)[0]=1; entry(0)[16]=1; le64(entry(0)+32,100); le64(entry(0)+40,199); entry_name(entry(0),"unrelated");
    entry(1)[0]=1; memcpy(entry(1)+16,uuid_gpt,16); le64(entry(1)+32,300); le64(entry(1)+40,799); entry_name(entry(1),"ARMADA_BACKUP");
    reseal(); reads=writes=0; read_error=0;
}
static int find(struct kshim_partition *p) { return kshim_gpt_find_backup(&dev,p,scratch,sizeof(scratch)); }
static int find_boot(struct kshim_partition *p) { return kshim_gpt_find_linux_boot(&dev,p,scratch,sizeof(scratch)); }
static void test_boundaries(void) {
    /* Missing bounds checks would permit callbacks for past-end/wrapped IO. */
    fixture(512); unsigned before=reads;
    assert(kshim_block_read(&dev,1024,1,scratch)==KSHIM_STORAGE_RANGE);
    assert(kshim_block_read(&dev,UINT64_MAX,2,scratch)==KSHIM_STORAGE_RANGE);
    assert(kshim_block_read(&dev,0,0,scratch)==KSHIM_STORAGE_ARG);
    assert(reads==before);
    assert(kshim_block_read(&dev,1023,1,scratch)==0);
    assert(kshim_block_write(&dev,1024,1,scratch)==KSHIM_STORAGE_RANGE && writes==0);
    dev.block_size=1024; assert(kshim_block_read(&dev,0,1,scratch)==KSHIM_STORAGE_ARG);
    dev.block_size=512; dev.write=0; assert(kshim_block_write(&dev,0,1,scratch)==KSHIM_STORAGE_READ_ONLY);
    dev.flush=0; assert(kshim_block_flush(&dev)==KSHIM_STORAGE_READ_ONLY);
    read_error=1; assert(kshim_block_read(&dev,0,1,scratch)==KSHIM_STORAGE_IO);
}
static void test_gpt(unsigned bs) {
    /* Wrong GUID byte order, omitted checks or accepting first name wins fail here. */
    static const unsigned char want_uuid[16]={0xb0,0xe3,0x4a,0x51,0x64,0x12,0x45,0xec,0xb0,0x45,0xbe,0xf3,0x66,0x4d,0x14,0xd3};
    struct kshim_partition p;
    fixture(bs); assert(find(&p)==0); assert(p.first_lba==300 && p.last_lba==799);
    assert(memcmp(p.uuid,want_uuid,16)==0 && writes==0);
    fixture(bs); disk[bs+16]^=1; assert(find(&p)==KSHIM_STORAGE_CRC);
    fixture(bs); entry(3)[127]^=1; assert(find(&p)==KSHIM_STORAGE_CRC);
    fixture(bs); le64(entry(0)+40,300); reseal(); assert(find(&p)==KSHIM_STORAGE_RANGE);
    fixture(bs); le64(entry(1)+32,800); reseal(); assert(find(&p)==KSHIM_STORAGE_RANGE);
    fixture(bs); le64(entry(1)+40,991); reseal(); assert(find(&p)==KSHIM_STORAGE_RANGE);
    fixture(bs); le64(entry(0)+32,33); reseal(); assert(find(&p)==KSHIM_STORAGE_RANGE);
    fixture(bs); entry(2)[0]=1; entry(2)[16]=2; le64(entry(2)+32,150); le64(entry(2)+40,250); reseal(); assert(find(&p)==KSHIM_STORAGE_RANGE);
    fixture(bs); entry_name(entry(0),"ARMADA_BACKUP"); reseal(); assert(find(&p)==KSHIM_STORAGE_CONFLICT);
    fixture(bs); entry_name(entry(1),"ARMADA_BACKUP-old"); reseal(); assert(find(&p)==KSHIM_STORAGE_NOT_FOUND);
    fixture(bs); memset(entry(1)+16,0,16); reseal(); assert(find(&p)==KSHIM_STORAGE_FORMAT);
    fixture(bs); le64(disk+bs+72,1023); reseal(); assert(find(&p)==KSHIM_STORAGE_RANGE);
    fixture(bs); le64(disk+bs+32,1022); reseal(); assert(find(&p)==KSHIM_STORAGE_FORMAT);
    fixture(bs); le32(disk+bs+80,257); reseal(); assert(find(&p)==KSHIM_STORAGE_FORMAT);
    /* Extended entries and later-block corruption exercise the complete CRC,
     * including bytes beyond the selected partition and the first table block. */
    fixture(bs); memmove(entry(0)+4096,entry(1),128); le32(disk+bs+84,4096);
    le32(disk+bs+88,fixture_crc(entry(0),16384)); le32(disk+bs+16,0); le32(disk+bs+16,fixture_crc(disk+bs,92));
    assert(find(&p)==0 && p.first_lba==300 && p.last_lba==799);
    entry(0)[16383]^=1; assert(find(&p)==KSHIM_STORAGE_CRC);
    fixture(bs); le32(disk+bs+12,128); disk[bs+100]=17; le32(disk+bs+16,0); le32(disk+bs+16,fixture_crc(disk+bs,128));
    assert(find(&p)==0); disk[bs+100]^=1; assert(find(&p)==KSHIM_STORAGE_CRC);
    fixture(bs); read_error=1; assert(find(&p)==KSHIM_STORAGE_IO);
    fixture(bs); assert(kshim_gpt_find_backup(&dev,&p,scratch,8191)==KSHIM_STORAGE_ARG);
    assert(writes==0);
}
static void seed_boot(const char *name) {
    static const unsigned char uuid_boot[16]={0x11,0x22,0x33,0x44,0x55,0x66,0x77,0x88,0x99,0xaa,0xbb,0xcc,0xdd,0xee,0x11,0x22};
    entry(2)[0]=1; memcpy(entry(2)+16,uuid_boot,16);
    le64(entry(2)+32,800); le64(entry(2)+40,899);
    memset(entry(2)+56,0,72);
    for(unsigned i=0;name && name[i];i++) entry(2)[56+2*i]=(unsigned char)name[i];
    reseal();
}
static void test_linux_boot(unsigned bs) {
    /* ARMADA_BOOT must be selected by exact (NUL-terminated UTF-16LE) name,
     * with the correct range/UUID, while ARMADA_BACKUP keeps prior behavior. */
    static const unsigned char want_backup[16]={0xb0,0xe3,0x4a,0x51,0x64,0x12,0x45,0xec,0xb0,0x45,0xbe,0xf3,0x66,0x4d,0x14,0xd3};
    static const unsigned char want_boot[16]={0x44,0x33,0x22,0x11,0x66,0x55,0x88,0x77,0x99,0xaa,0xbb,0xcc,0xdd,0xee,0x11,0x22};
    struct kshim_partition p;
    /* No ARMADA_BOOT present: NOT_FOUND, no writes. */
    fixture(bs); assert(find_boot(&p)==KSHIM_STORAGE_NOT_FOUND);
    /* ARMADA_BACKUP still found via old entry point. */
    assert(find(&p)==0 && p.first_lba==300 && p.last_lba==799);
    assert(memcmp(p.uuid,want_backup,16)==0 && writes==0);
    /* Exact match selects correct range and UUID. */
    fixture(bs); seed_boot("ARMADA_BOOT"); assert(writes==0);
    assert(find_boot(&p)==0); assert(p.first_lba==800 && p.last_lba==899);
    assert(memcmp(p.uuid,want_boot,16)==0);
    /* ARMADA_BACKUP behavior unchanged in the presence of ARMADA_BOOT. */
    struct kshim_partition pb; assert(find(&pb)==0);
    assert(pb.first_lba==300 && pb.last_lba==799 && memcmp(pb.uuid,want_backup,16)==0);
    assert(writes==0);
    /* Suffix / prefix must not match. */
    fixture(bs); seed_boot("ARMADA_BOOT-old"); assert(find_boot(&p)==KSHIM_STORAGE_NOT_FOUND);
    fixture(bs); seed_boot("ARMADA_BOOTX"); assert(find_boot(&p)==KSHIM_STORAGE_NOT_FOUND);
    fixture(bs); seed_boot("xARMADA_BOOT"); assert(find_boot(&p)==KSHIM_STORAGE_NOT_FOUND);
    fixture(bs); seed_boot("ARMADA_BOO"); assert(find_boot(&p)==KSHIM_STORAGE_NOT_FOUND);
    /* Duplicate exact names rejected. */
    fixture(bs); seed_boot("ARMADA_BOOT");
    entry(3)[0]=1; entry(3)[16]=3; le64(entry(3)+32,900); le64(entry(3)+40,950);
    memset(entry(3)+56,0,72);
    for(unsigned i=0;"ARMADA_BOOT"[i];i++) entry(3)[56+2*i]=(unsigned char)"ARMADA_BOOT"[i];
    reseal(); assert(find_boot(&p)==KSHIM_STORAGE_CONFLICT);
    /* CRC failure surfaces even without a matching entry. */
    fixture(bs); assert(find_boot(&p)==KSHIM_STORAGE_NOT_FOUND);
    fixture(bs); disk[bs+16]^=1; assert(find_boot(&p)==KSHIM_STORAGE_CRC);
    /* IO failure propagated. */
    fixture(bs); read_error=1; assert(find_boot(&p)==KSHIM_STORAGE_IO);
    /* Buffer-too-small argument check. */
    fixture(bs); seed_boot("ARMADA_BOOT");
    assert(kshim_gpt_find_linux_boot(&dev,&p,scratch,8191)==KSHIM_STORAGE_ARG);
    /* Small buffer larger than required entry table is accepted. */
    assert(kshim_gpt_find_linux_boot(&dev,&p,scratch,8192)==0);
    assert(writes==0);
}
static void test_wuji_gpt_copies(void) {
    fixture(4096);
    entry_name(entry(1), "userdata");
    reseal();
    unsigned char *secondary = disk + 1023u * dev.block_size;
    unsigned char *secondary_entries = disk + 1019u * dev.block_size;
    memcpy(secondary, disk + dev.block_size, dev.block_size);
    memcpy(secondary_entries, entry(0), dev.block_size);
    le64(secondary + 24, 1023);
    le64(secondary + 32, 1);
    le64(secondary + 72, 1019);
    le32(secondary + 16, 0);
    le32(secondary + 16, fixture_crc(secondary, 92));
    struct kshim_partition a, b;
    struct kshim_gpt_identity ia, ib;
    assert(kshim_gpt_find_userdata(&dev, false, &a, &ia, scratch, sizeof(scratch)) == 0);
    assert(kshim_gpt_find_userdata(&dev, true, &b, &ib, scratch, sizeof(scratch)) == 0);
    assert(a.first_lba == 300 && b.first_lba == 300 && a.last_lba == 799 && b.last_lba == 799);
    assert(memcmp(a.uuid, b.uuid, sizeof(a.uuid)) == 0);
    assert(ia.entries_crc == ib.entries_crc && ia.entries_crc == fixture_crc(entry(0), 512));
    assert(ia.header_crc != ib.header_crc && ib.header_crc == fixture_crc(secondary, 4096));
    assert(memcmp(ia.disk_uuid, ib.disk_uuid, sizeof(ia.disk_uuid)) == 0);
    secondary_entries[127] ^= 1;
    assert(kshim_gpt_find_userdata(&dev, true, &b, &ib, scratch, sizeof(scratch)) == KSHIM_STORAGE_CRC);
    le64(secondary + 72, 900);
    le32(secondary + 16, 0);
    le32(secondary + 16, fixture_crc(secondary, 92));
    assert(kshim_gpt_find_userdata(&dev, true, &b, &ib, scratch, sizeof(scratch)) == KSHIM_STORAGE_RANGE);
    assert(writes == 0);
}
int main(void) {
    assert(fixture_crc((const unsigned char *)"123456789",9)==0xcbf43926u);
    test_wuji_gpt_copies();
    test_boundaries(); test_gpt(512); test_gpt(4096);
    test_linux_boot(512); test_linux_boot(4096);
    assert(kshim_crc32("123456789",9)==0xcbf43926u);
    assert(kshim_crc32("",0)==0);
    puts("PASS storage_block: bounds, 512/4096 GPT CRC, GUID, uniqueness, overlap, IO");
    return 0;
}
